"""Layered sprite geometry and native-pixel rendering, independent of the motion clock.

Transforms map each part ID to (world_x, world_y, radians, (scale_x, scale_y)).
Positions use native pixel centres. Part insertion order is the compositing order.
"""
import math

from PIL import Image, ImageChops, ImageOps
from layer_review import check_structure, visibility_changes
from rig import check


def continuous_layer(tile, size, inverse, *, mesh=False):
    """Sample a single RGBA layer at native resolution. Never blend adjacent frames.

    Coordinates are Pillow source coordinates before padding. Pass either an
    inverse affine map or a list of (destination box, source quad) mesh cells.
    """
    if mesh:
        method = Image.Transform.MESH
        mapping = [(box, tuple(v+2 for v in quad)) for box, quad in inverse]
    else:
        method = Image.Transform.AFFINE
        a,b,c,d,e,f = inverse
        mapping = a,b,c+2,d,e,f+2
    src = ImageOps.expand(tile, 2).convert("RGBa")
    linear = src.transform(size, method, mapping, Image.Resampling.BILINEAR)
    sharp = src.transform(size, method, mapping, Image.Resampling.BICUBIC)
    alpha = linear.getchannel("a")
    layer = Image.composite(sharp, linear, alpha).convert("RGBA")
    layer.putalpha(alpha)
    return layer


def style_clock(style_mode, ticks, tick_ms):
    """Keep the clip length. Classic poses share one half-rate exposure clock."""
    check(style_mode in ("legacy", "fluid", "crisp"), "Unknown style_mode")
    check(type(ticks) is int and ticks > 0 and type(tick_ms) is int and tick_ms > 0,
          "Expected a positive tick count and duration")
    if style_mode == "crisp":
        check(ticks % 2 == 0 and 8 <= 1000/(2*tick_ms) <= 12,
              "Classic pixel timing needs an even sequence and 8-12 exposures/s")
        return ticks//2, tick_ms*2
    return ticks, tick_ms


def style_follow(style_mode, overrides=None):
    """Only continuous modes use subpixel stabilization. Face protection is separate."""
    if style_mode == "crisp":
        return [1, 1, 1]
    ratios = overrides if overrides is not None else (
        [.8, 1, .8] if style_mode == "fluid" else [1, 1, 1])
    check_head_follow(ratios)
    return ratios


def pixel_wave(phase, amplitude):
    """Integer displacement sampled on the common exposure clock."""
    return round(amplitude * math.sin(phase))


def grid_pose(transforms):
    """Quantize after solving the chain so rounding errors do not accumulate."""
    return {k: (round(x), round(y), angle, scale)
            for k, (x, y, angle, scale) in transforms.items()}


def turn(v, angle, stretch=(1, 1)):
    x, y = v[0]*stretch[0], v[1]*stretch[1]
    c, s = math.cos(angle), math.sin(angle)
    return x*c-y*s, x*s+y*c


def attach(parent, offset):
    x, y, angle, stretch = parent
    u, v = turn(offset, angle, stretch)
    return x+u, y+v


def offset(a, b):
    return a[0]-b[0], a[1]-b[1]


def rotation(a, b):
    return math.atan2(b[1], b[0])-math.atan2(a[1], a[0])


def check_head_follow(ratios):
    check(isinstance(ratios, (list, tuple)) and len(ratios) == 3 and
          all(type(v) in (float, int) and 0 < v <= 1 for v in ratios),
          "Use head_follow [sway, lift, nod] with ratios in (0, 1]")


def follow_head(target, reference, ratios):
    """Damp only the residual sway, lift and nod relative to a moving reference.

    Both transforms use the same unwrapped world angles. The caller includes
    intended travel, turns and large pose changes in the reference and resolves
    child layers after this step. The positional correction is capped at 1/4 px.
    """
    check_head_follow(ratios)
    sx, sy, nod = ratios
    if sx == sy == nod == 1:
        return target
    x, y, angle, scale = target
    dx, dy = offset(target, reference)
    dx, dy = dx*(1-sx), dy*(1-sy)
    limit = .25/max(.25, math.hypot(dx, dy))
    return (x-dx*limit, y-dy*limit,
            reference[2] + (angle-reference[2])*nod, scale)


def knee(hip, ankle, thigh, shin):
    """Intersect the two bone circles, choosing the forward (+x) solution."""
    dx, dy = offset(ankle, hip)
    d = math.hypot(dx, dy)
    check(abs(thigh-shin) < d < thigh+shin, "Leg cannot reach. Adjust stance or amplitude.")
    along = (d*d+thigh*thigh-shin*shin)/(2*d)
    bend = math.sqrt(max(0, thigh*thigh-along*along))
    return (hip[0]+(dx*along+dy*bend)/d, hip[1]+(dy*along-dx*bend)/d)


class MotionRenderer:
    """Render a prepared rig and check contact under visible occluding layers."""

    def __init__(self, *, parts, root, structure, anchors, mapped, unit, head=None,
                 face_box=None, samples=4, sampling="detail", label="pose", style_mode="legacy"):
        check(style_mode in ("legacy", "fluid", "crisp"), "Unknown style_mode")
        self.style_mode = style_mode
        check(root in parts and parts[root]["parent"] is None, "Invalid rig root")
        check(type(samples) is int and samples in (4, 12), "Use 4 or 12 samples")
        check(sampling in ("detail", "soft"), "Choose detail or soft sampling")
        check(math.isfinite(unit) and unit > 0, "Invalid joint scale")
        self.parts, self.root, self.head = parts, root, head
        self.label, self.unit = label, unit
        self.anchors, self.structure = anchors, structure
        self.samples, self.sampling = ((1, "nearest") if style_mode == "crisp"
                                       else (samples, sampling))
        self.mapped = set(mapped)
        check(root in self.mapped and self.mapped <= parts.keys() and
              all(parts[n]["parent"] in self.mapped for n in self.mapped - {root}),
              "Contact checks need a connected set of joints")
        self.p = {name: tuple(p["pivot"]) for name, p in parts.items()}
        self.size = parts[root]["image"].size
        check(face_box is None or head in parts, "Face protection requires a head layer")
        # A face is a small, rigid cluster, not a second floating overlay.
        self.face_box = face_box
        self.face_colors = []
        if self.face_box is not None:
            box = self.face_box
            check(isinstance(box, list) and len(box) == 4 and all(type(v) is int for v in box)
                  and 0 <= box[0] < box[2] <= self.size[0] and 0 <= box[1] < box[3] <= self.size[1],
                  "Invalid face_box on the native canvas")
            self.face = self.parts[self.head]["image"].crop(box)
            check(self.face.getchannel("A").getextrema() == (255, 255),
                  "Keep face_box inside the opaque part of the head")
            colors = self.face.getcolors(maxcolors=self.face.width*self.face.height)
            self.face_colors = [rgba[:3] for _,rgba in sorted(colors, reverse=True)][:64]
        self.tiles = {}
        for name, part in self.parts.items():
            box = part["image"].getbbox()
            self.tiles[name] = (box, part["image"].crop(box))

    def face_origin(self, transforms):
        l,t,r,b = self.face_box
        middle = ((l+r-1)/2, (t+b-1)/2)
        x,y = attach(transforms[self.head], offset(middle, self.p[self.head]))
        return l+round(x-middle[0]), t+round(y-middle[1])

    def raster(self, transforms):
        w, h = self.size
        S = self.samples
        if self.style_mode == "crisp":
            transforms = grid_pose(transforms)
        canvas = Image.new("RGBA", (w*S, h*S))
        masks = {}
        native_layers = {}
        for name, (box, tile) in self.tiles.items():
            x, y, angle, (sx, sy) = transforms[name]
            px, py = self.p[name]
            x, y = x+.5, y+.5
            px, py = px+.5-box[0], py+.5-box[1]
            corners = [turn((u-px, v-py), angle, (sx, sy))
                       for u in (0, tile.width) for v in (0, tile.height)]
            left, top = math.floor(S*(x+min(u for u,_ in corners))), math.floor(S*(y+min(v for _,v in corners)))
            right, bottom = math.ceil(S*(x+max(u for u,_ in corners))), math.ceil(S*(y+max(v for _,v in corners)))
            c, s = math.cos(angle), math.sin(angle)
            dx, dy = left/S-x, top/S-y
            matrix = (c/S/sx, s/S/sx, px+(dx*c+dy*s)/sx,
                      -s/S/sy, c/S/sy, py+(-dx*s+dy*c)/sy)
            layer = tile.transform((right-left, bottom-top), Image.Transform.AFFINE,
                                   matrix, resample=Image.Resampling.NEAREST)
            if name == self.head and self.face_box:
                # Snap only the face in the head layer, before hair or collars
                # are composited. Keep the original pose and the native grid.
                fx, fy = self.face_origin(transforms)
                x0, y0 = min(left,fx*S), min(top,fy*S)
                x1, y1 = max(right,(fx+self.face.width)*S), max(bottom,(fy+self.face.height)*S)
                layer = layer.crop((x0-left,y0-top,x1-left,y1-top))
                left, top = x0, y0
                pixels = self.face.resize((self.face.width*S, self.face.height*S), Image.Resampling.NEAREST)
                layer.paste(pixels, (fx*S-left, fy*S-top))
            l,t,r,b = layer.getbbox()
            check(left+l >= S and top+t >= S and left+r <= (w-1)*S
                  and top+b <= (h-1)*S, f"Check canvas padding at {name}")
            canvas.alpha_composite(layer, (left, top))
            # Align to the canvas grid before downsampling each cropped mask.
            u, v = left // S, top // S
            nw, nh = (right+S-1)//S-u, (bottom+S-1)//S-v
            aligned = layer.getchannel("A").crop((u*S-left, v*S-top, (u+nw)*S-left, (v+nh)*S-top))
            native_layers[name] = Image.new("L", self.size)
            native_layers[name].paste(aligned.resize((nw, nh), Image.Resampling.BOX), (u,v))
            if name in self.mapped:
                masks[name] = (left, top, layer.getchannel("A"))
        self._review(transforms, native_layers, masks)
        if self.style_mode == "crisp":
            # The native grid has already been sampled with nearest neighbour.
            # Do not introduce coverage blends or interpolate colours.
            canvas.putalpha(canvas.getchannel("A").point(lambda a: 255 if a >= 112 else 0))
            return canvas
        # Coverage determines the silhouette. Keep texture near the pixel centre.
        out = canvas.resize(self.size, Image.Resampling.BOX)
        centre = canvas.resize(self.size, Image.Resampling.NEAREST)
        if S == 12:
            taps = canvas.resize((2*w, 2*h), Image.Resampling.NEAREST)
            wide = taps.resize(self.size, Image.Resampling.BOX)
            if self.sampling == "detail":
                # Sample on both sides of the centre so a small translation does
                # not flip a whole row of pixels on a single clock tick.
                def tap(dx, dy):
                    return canvas.transform(self.size, Image.Transform.AFFINE,
                                            (S,0,dx,0,S,dy), resample=Image.Resampling.NEAREST)
                inner = Image.blend(Image.blend(tap(-1,-1), tap(-1,0), .5),
                                    Image.blend(tap(0,-1), centre, .5), .5)
                centre = Image.blend(inner, wide, .1)
            else:
                centre = wide
        # A small coverage contribution keeps motion readable between grid crossings.
        weight = (.94 if S == 12 else .82) if self.sampling == "detail" else .36
        colour = Image.blend(out, centre, weight)
        if self.face_box:
            # Evaluate the final visible surface at each native face pixel centre.
            # A partial fringe must not wash out the eyes. Foreground still wins.
            fx, fy = self.face_origin(transforms)
            region = fx*S, fy*S, (fx+self.face.width)*S, (fy+self.face.height)*S
            visible = canvas.crop(region).resize(self.face.size, Image.Resampling.NEAREST)
            colour.paste(visible, (fx, fy))
        colour.putalpha(out.getchannel("A"))
        out.paste(colour, mask=centre.getchannel("A"))
        out.putalpha(out.getchannel("A").point(lambda a: 255 if a >= 112 else 0))
        return out

    def _review(self, transforms, native_layers, masks):
        S = self.samples
        self.pose_checks = check_structure(self.structure, self.parts, native_layers, transforms, self.label)
        def project(name, point):
            return attach(transforms[name], offset(point, self.p[name]))
        self.pose_checks["occlusion"] = visibility_changes(native_layers, self.anchors, project)
        # Require actual overdraw at a joint, even if an unrelated layer masks a gap.
        for name in sorted(self.mapped - {self.root}):
            parent = self.parts[name]["parent"]
            x, y = (round((z+.5)*S) for z in transforms[name][:2])
            radius = max(2, round(3*self.unit))*S
            def patch(key):
                l,t,im = masks[key]
                return im.crop((x-l-radius,y-t-radius,x-l+radius,y-t+radius))
            overlap = ImageChops.darker(patch(name), patch(parent))
            check(sum(overlap.histogram()[128:]) >= S*S, f"Missing joint overlap: {parent}/{name}")


def body_regions(rig, keys):
    """Native head, shoulder and joint regions for a biped pose sequence."""
    boxes = {}
    for name in sorted(rig.mapped):
        radius = max(3, round(5*rig.unit))
        coords = [frame[name] for frame in keys]
        if name == rig.head:
            l,t,r,b = rig.parts[name]["image"].getbbox()
            boxes["head_core"] = ((3*l+r)//4, (3*t+b)//4, (l+3*r+3)//4, (t+3*b+3)//4)
        xs, ys = zip(*coords)
        boxes["joint_"+name] = (max(0,round(min(xs))-radius), max(0,round(min(ys))-radius),
                                min(rig.size[0],round(max(xs))+radius+1),
                                min(rig.size[1],round(max(ys))+radius+1))
    # Independent shoulder sample so animated hair cannot conceal a head hold.
    ax, ay = (round(sum(rig.p[arm[0]][i] for arm in rig.arms)/2) for i in (0,1))
    radius = max(3, round(6*rig.unit))
    boxes["shoulder"] = (max(0,ax-radius), max(0,ay-radius//2),
                         min(rig.size[0],ax+radius+1), min(rig.size[1],ay+radius+1))
    return boxes
