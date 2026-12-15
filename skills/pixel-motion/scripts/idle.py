"""Side-view idle cycle for an articulated, layered PixelMotion rig."""
import argparse
import hashlib
from copy import copy
import json
import math
from pathlib import Path

from PIL import Image, ImageChops
from preview import layout, save_gif, save_webp
from detail import compare as compare_detail
from rig import check, read_rig, checked_pose, pose
from layer_review import check_structure
from hands import select_hands
from regions import inspect as inspect_regions

N = 48
RAD = math.pi / 180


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


def knee(hip, ankle, thigh, shin):
    """Intersect the two bone circles, choosing the forward (+x) solution."""
    dx, dy = offset(ankle, hip)
    d = math.hypot(dx, dy)
    check(abs(thigh-shin) < d < thigh+shin, "Leg cannot reach. Adjust stance or amplitude.")
    along = (d*d+thigh*thigh-shin*shin)/(2*d)
    bend = math.sqrt(max(0, thigh*thigh-along*along))
    return (hip[0]+(dx*along+dy*bend)/d, hip[1]+(dy*along-dx*bend)/d)


class Idle:
    def __init__(self, path, amount=1):
        data, ref, self.parts = read_rig(path)
        check((data["view"], data["facing"]) == ("side", "right"), "Use a right-facing side rig")
        check(0 < amount <= 2, "Amount must be in (0, 2]")
        self.version = data["version"]
        rest, _ = pose(self.parts, {})
        self.amount, self.size = amount, rest.size
        if data["reference_mode"] == "exact":
            check(not ImageChops.difference(rest.convert("RGBa"), ref.convert("RGBa")).getbbox(alpha_only=False),
                  "Rest pose differs from reference")
        cfg = data["idle"]
        body = cfg["body"]
        check(len(body) in (3, 4), "Map hips, chest, optional neck, head")
        self.root, self.chest, self.head = body[0], body[1], body[-1]
        self.neck = body[2] if len(body) == 4 else None
        self.legs, self.arms = cfg["legs"], cfg["arms"]
        self.lag = cfg.get("lag", {})
        check(len(self.legs) == len(self.arms) == 2, "Supply two legs and two arms")
        self.p = {k: tuple(part["pivot"]) for k, part in self.parts.items()}
        mapped = set()
        for parent, chain in [(None, cfg["body"])] + [(self.root, s) for s in self.legs] + [
                (self.chest, s) for s in self.arms]:
            check(parent is None or len(chain) == 3, "Map three joints per limb")
            for k in chain:
                check(k not in mapped and k in self.parts and self.parts[k]["parent"] == parent,
                      f"Missing, duplicate or misparented joint: {k}")
                mapped.add(k)
                parent = k
        self.mapped = mapped
        self.preflight = {}
        self.structure = data.setdefault("structure", {})
        check(isinstance(self.structure, dict), "Invalid structure")
        joints = self.structure.setdefault("joints", {})
        check(isinstance(joints, dict), "Invalid structure.joints")
        for joint in sorted(mapped - {self.root}):
            joints.setdefault(joint, [3, 1])
        checked_pose(data, self.parts, "rest", self.preflight)
        for key in ("fold", "reach"):
            if key in data.get("tests", {}):
                checked_pose(data, self.parts, key, self.preflight)
        # A face is a small, rigid cluster, not a second floating overlay.
        self.face_box = cfg.get("face_box")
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
        check(set(self.lag) <= set(self.parts)-mapped, "Only map secondary layers in lag")
        for a, delay in self.lag.values():
            check(math.isfinite(a) and math.isfinite(delay), "Invalid lag")
        self.bones = []
        for thigh, shin, foot in self.legs:
            h, k, f = (self.p[n] for n in (thigh, shin, foot))
            u, v = math.dist(h, k), math.dist(k, f)
            check(h[1] < k[1] < f[1] and (k[0]-h[0])*(f[1]-h[1]) >= (f[0]-h[0])*(k[1]-h[1]),
                  "Check knee bend and hip/ankle heights in side view")
            self.bones.append((u, v))
        self.unit = sum(u+v for u,v in self.bones)/80
        # Short legs travel less than 0.08 pixels per tick near mid-breath.
        # Keep the movement visible without speeding up the clock or scarf.
        self.sampling = cfg.get("sampling", "detail")
        check(self.sampling in ("detail", "soft"), "Choose detail or soft sampling")
        self.samples = cfg.get("samples", 12 if self.unit < .8 else 4)
        check(self.samples in (4, 12) and type(self.samples) is int, "Use 4 or 12 samples")
        # Reserve flexion for rigs whose standing legs are nearly straight.
        extra = min(.10, .14*self.unit, max(0, .8-self.unit)*1.5)
        self.lift = cfg.get("lift_px", .74*self.unit+extra)*amount
        check(math.isfinite(self.lift) and self.lift > 0, "Use a positive lift_px")
        self.settle = 0
        for (thigh, _, foot), (u,v) in zip(self.legs, self.bones):
            dx, dy = offset(self.p[foot], self.p[thigh])
            reach = math.sqrt(max(0, (u+v)**2-dx**2))
            self.settle = max(self.settle, dy+self.lift+.13*self.unit-reach)
        self.stand = rest
        self.hand_styles = cfg.get("hand_styles", {})
        self.parts = select_hands(self.parts, self.hand_styles)
        self.tiles = {}
        for name, part in self.parts.items():
            box = part["image"].getbbox()
            self.tiles[name] = (box, part["image"].crop(box))

    def solve(self, frame):
        t = math.tau*(frame % N)/N
        amp = self.amount
        breath = amp*math.sin(t-.12*math.cos(t))
        sway = math.sin(t-.32)
        x, y = self.p[self.root]
        flat = (1, 1)
        out = {self.root: (x, y+self.settle-self.lift*sway, 0, flat)}

        def origin(n):
            parent = self.parts[n]["parent"]
            return attach(out[parent], offset(self.p[n], self.p[parent]))

        # Move the shoulder chain without pumping fine costume details in size.
        out[self.chest] = (*origin(self.chest), -1.8*RAD*breath,
                           (1+.015*breath, 1+.03*breath))
        if self.neck:
            out[self.neck] = (*origin(self.neck), out[self.chest][2], flat)
        hx, hy = origin(self.head)
        # The head nods less than the shoulders. Neck follows the chest anchor.
        out[self.head] = (hx, hy+self.unit*breath, -.65*RAD*amp*math.sin(t-.22), flat)
        for (thigh, shin, foot), (u, v) in zip(self.legs, self.bones):
            h, f = origin(thigh), self.p[foot]
            k = knee(h, f, u, v)
            out[thigh] = (*h, rotation(offset(self.p[shin], self.p[thigh]), offset(k,h)), flat)
            out[shin] = (*k, rotation(offset(f,self.p[shin]), offset(f,k)), flat)
            out[foot] = (*f, 0, flat)
        for i, (upper, lower, hand) in enumerate(self.arms):
            swing = (1 if i == 0 else -.65)*RAD*amp
            out[upper] = (*origin(upper), swing*math.sin(t), flat)
            out[lower] = (*origin(lower), -swing*math.sin(t-.15), flat)
            out[hand] = (*origin(hand), -swing*math.sin(t-.27), flat)

        def extra(name):
            if name not in out:
                parent = self.parts[name]["parent"]
                extra(parent)
                a, delay = self.lag.get(name, (0, 0))
                angle = out[parent][2]+RAD*a*amp*math.sin(t-delay)
                out[name] = (*origin(name), angle, flat)
        for name in self.parts:
            extra(name)
        return out

    def face_origin(self, transforms):
        l,t,r,b = self.face_box
        middle = ((l+r-1)/2, (t+b-1)/2)
        x,y = attach(transforms[self.head], offset(middle, self.p[self.head]))
        return l+round(x-middle[0]), t+round(y-middle[1])

    def raster(self, transforms):
        w, h = self.size
        S = self.samples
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
        check_structure(self.structure, self.parts, native_layers, transforms, "idle")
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

    def cycle(self):
        frames, keys = [], []
        for k in range(N+1):
            state = self.solve(k)
            try:
                frame = self.raster(state)
            except ValueError as exc:
                raise ValueError(f"Frame {k+1}: {exc}") from exc
            if k == N:
                check(frame.tobytes() == frames[0].tobytes(), "Loop mismatch")
                break
            frames.append(frame)
            keys.append({n: [round(x, 4), round(y, 4)] for n,(x,y,_,_) in state.items()})
        for _,_,foot in self.legs:
            l,_,r,b = self.parts[foot]["image"].getbbox()
            sole = (l, b-2, r, b)
            check(len({fr.crop(sole).tobytes() for fr in frames}) == 1, f"Sole changed: {foot}")
        return frames, keys


def pivot(rig):
    soles = [rig.parts[foot]["image"].getbbox()[3] for _,_,foot in rig.legs]
    return round(rig.p[rig.root][0]), max(soles)


def key_poses(rig, folder, background=None, ground_y=None, verify=False):
    """Render only anchor poses, or verify that the inspected art still matches."""
    # Find the true highest and lowest hips from the solver, without baking a cycle.
    states = [rig.solve(k) for k in range(N)]
    by_height = lambda k: states[k][rig.root][1]
    indices = sorted({0, N//2, N-1, min(range(N), key=by_height), max(range(N), key=by_height)})
    frames = {"stand": rig.stand}
    for k in indices:
        frames[f"key-{k:02d}"] = rig.raster(states[k])
    bg, (origin,) = layout([list(frames.values())], pivot(rig), background, ground_y)
    if not verify:
        folder.mkdir(parents=True, exist_ok=False)
    report = dict(version=rig.version, amount=rig.amount, face_box=rig.face_box,
                  hand_styles=rig.hand_styles, sampling=rig.sampling, samples=rig.samples, pivot=pivot(rig), origin=origin,
                  visual_review_required=True, keys=indices, images={})
    for name, frame in frames.items():
        scene = bg.copy()
        scene.paste(frame, origin, frame.getchannel("A"))
        for suffix, image in (("", frame), ("-scene", scene)):
            file = folder/(name+suffix+".png")
            digest = hashlib.sha256(image.tobytes()).hexdigest()
            if verify:
                with Image.open(file) as old:
                    check(old.format == "PNG" and old.size == image.size and old.mode == image.mode
                          and old.tobytes() == image.tobytes(), f"Recheck changed pose: {file.name}")
            else:
                image.save(file)
            report["images"][file.name] = digest
    # This is evidence of what was rendered, never an automatic visual approval.
    file = folder/"poses.json"
    raw = json.dumps(report, indent=2)
    if verify:
        check(file.read_text(encoding="utf8") == raw, "Recheck changed pose settings")
    else:
        file.write_text(raw, encoding="utf8")
    return report


def review_cycle(rig, out, keys, tick, origin):
    """Read the saved frames and the encoded preview, not the in-memory motion."""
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
    dx, dy = origin
    with Image.open(out/"idle.gif") as gif:
        regions = {k: (max(0,l+dx), max(0,t+dy), min(gif.width,r+dx), min(gif.height,b+dy))
                   for k,(l,t,r,b) in boxes.items()}
    review = {"structure": rig.preflight, "visual_review_required": True,
              "native": inspect_regions(out/"frames", boxes, tick=tick, loop=True),
              "preview": inspect_regions(out/"idle.gif", regions, loop=True)}
    stand = rig.stand
    detail_boxes = {"head": boxes["head_core"], "chest": boxes["joint_"+rig.chest],
                    "waist": boxes["joint_"+rig.root]}
    report = compare_detail(out, stand, origin, tick, N, detail_boxes)
    review["detail"] = report
    (out/"review.json").write_text(json.dumps(review, indent=2), encoding="utf8")
    check(review["preview"]["known_timing"] and review["preview"]["total_ms"] == N*tick,
          "Recheck exported idle.gif frame delays")


def save_cycle(rig, out, frames, keys, tick, background, ground_y):
    w,h = rig.size
    (out/"frames").mkdir(parents=True)
    atlas = Image.new("RGBA", (8*w, 6*h))
    for i, frame in enumerate(frames):
        frame.save(out/"frames"/f"{i:02}.png")
        atlas.paste(frame, ((i%8)*w, (i//8)*h))
    atlas.save(out/"idle.png")
    origin, = save_gif(out/"idle.gif", [frames], tick, pivot(rig), rig.face_colors, background, ground_y)
    save_webp(out/"idle.webp", [frames], 1000/tick, pivot(rig), background, ground_y)
    report = dict(version=rig.version, frames=N, tick_ms=tick, total_ms=N*tick, amount=rig.amount,
                  face_mode="crisp" if rig.face_box else "soft",
                  size=[w,h], pivot=pivot(rig), columns=8, hand_styles=rig.hand_styles, sampling=rig.sampling, samples=rig.samples, lift_px=rig.lift,
                  settle_px=rig.settle, joints=keys, face_box=rig.face_box)
    (out/"idle.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    review_cycle(rig, out, keys, tick, origin)

def export(path, out, amount=1, tick=50, face="auto", background=None, ground_y=None,
           *, poses_only=False, reviewed=None):
    check(not out.exists(), "Choose a new output directory")
    check(type(tick) is int and 20 <= tick <= 500 and tick % 10 == 0, "Use 20..500 ms in 10 ms steps")
    check(face in ("auto","soft","crisp","both"), "Invalid face mode")
    rig = Idle(path, amount)
    if face in ("crisp","both"):
        check(rig.face_box, "Set idle.face_box before comparing facial details")
    if face == "soft":
        rig.face_box = None
    if poses_only:
        check(reviewed is None, "Choose a single pose review stage")
        return key_poses(rig, out, background, ground_y)
    if reviewed is not None:
        key_poses(rig, reviewed, background, ground_y, verify=True)
    if face == "both":
        soft = copy(rig)
        soft.face_box = None
        a, keys = soft.cycle()
        b, other_keys = rig.cycle()
        check(keys == other_keys, "Motion changed during face comparison")
        layout([a,b], pivot(rig), background, ground_y)
        save_cycle(soft,out/"soft",a,keys,tick,background,ground_y)
        save_cycle(rig,out/"crisp",b,keys,tick,background,ground_y)
        save_gif(out/"scene.gif", [a,b], tick, pivot(rig), rig.face_colors, background, ground_y)
        return a,b
    frames, keys = rig.cycle()
    layout([frames], pivot(rig), background, ground_y)
    save_cycle(rig,out,frames,keys,tick,background,ground_y)
    return frames


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("rig", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--tick-ms", type=int, default=50)
    cli.add_argument("--amount", type=float, default=1)
    cli.add_argument("--face", choices=("auto","soft","crisp","both"), default="auto")
    cli.add_argument("--background", type=Path)
    cli.add_argument("--ground-y", type=int)
    stage = cli.add_mutually_exclusive_group(required=True)
    stage.add_argument("--poses-only", action="store_true", help="Save only native key poses and their game scenes")
    stage.add_argument("--reviewed", type=Path, help="Folder of key poses you already inspected")
    args = cli.parse_args()
    try:
        export(args.rig, args.out, args.amount, args.tick_ms, args.face, args.background, args.ground_y,
               poses_only=args.poses_only, reviewed=args.reviewed)
        if args.poses_only:
            print("Inspect the actual poses in their scenes. Only after visual review use --reviewed with this folder.")
        else:
            print("Before delivery inspect review.json, native frames and decoded preview for seams and motion.")
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        cli.error(str(exc))
