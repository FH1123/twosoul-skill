"""Check native, transformed sprite layers before flattening a frame.

Call once per frame with individual alpha masks in the same camera space.
Contact failures block delivery. Crossings only mark regions for human review.
"""
from PIL import Image, ImageChops, ImageFilter
from hands import check_hands


def appearance_review(guide, rest):
    """Scan both native images, including areas without declared landmarks."""
    if guide.size != rest.size or guide.mode != "RGBA" or rest.mode != "RGBA":
        raise ValueError("Compare same-canvas RGBA guide and assembled sprite")
    w,h = guide.size

    def unmatched(src, dst):
        # Nearby artwork can round onto the next pixel. Do not wrap at edges.
        padded = dst.crop((-1,-1,w+1,h+1))
        best = Image.new("L", (w,h), 255)
        for dx in range(3):
            for dy in range(3):
                other = padded.crop((dx,dy,dx+w,dy+h))
                r,g,b,a = ImageChops.difference(src,other).split()
                peak = ImageChops.lighter(ImageChops.lighter(r,g),ImageChops.lighter(b,a))
                best = ImageChops.darker(best,peak)
        opaque = src.getchannel("a").point(lambda v: 255 if v >= 128 else 0)
        return ImageChops.darker(opaque,best.point(lambda v: 255 if v > 48 else 0))

    guide,rest = guide.convert("RGBa"),rest.convert("RGBa")
    lost,added = unmatched(guide,rest),unmatched(rest,guide)
    changed = ImageChops.lighter(lost,added)
    tiles = []
    bounds = changed.getbbox()
    if bounds:
        x,y,r,b = bounds
        for v in range(y//8*8,b,8):
            for u in range(x//8*8,r,8):
                box = (u,v,min(w,u+8),min(h,v+8))
                count = changed.crop(box).histogram()[255]
                if count:
                    tiles.append(dict(box=list(box),pixels=count,
                                      guide_only=lost.crop(box).histogram()[255],
                                      rest_only=added.crop(box).histogram()[255]))
    return dict(guide_only=lost.histogram()[255],rest_only=added.histogram()[255],
                review=sorted(tiles,key=lambda t:-t["pixels"]),visual_review_required=True)


def visible_samples(layers):
    """Sample each visible layer near the centre of occupied native grid cells."""
    covered = Image.new("L", next(iter(layers.values())).size)
    anchors, hidden = [], []
    for key in reversed(layers):
        layer = layers[key].point(lambda v: 255 if v >= 128 else 0)
        visible = ImageChops.subtract(layer,covered)
        covered = ImageChops.lighter(covered,layer)
        box = visible.getbbox()
        if not box:
            hidden.append(key)
            continue
        x,y,r,b = box
        pixels = visible.load()
        for top in range(y,b,12):
            for left in range(x,r,12):
                right,bottom = min(left+12,r),min(top+12,b)
                points = ((u,v) for v in range(top,bottom) for u in range(left,right) if pixels[u,v])
                def distance(p):
                    return (2*p[0]-left-right+1)**2 + (2*p[1]-top-bottom+1)**2
                pt = min(points,key=distance,default=None)
                if pt is not None:
                    anchors.append(("auto/"+key,key,pt,1))
    return anchors, hidden


def validate_landmarks(guide, layers, rules):
    """Validate the plan before generating independent artwork."""
    if not isinstance(rules, dict) or not rules:
        raise ValueError("Mark visible guide regions in structure.guide_visibility before freezing")
    w,h = guide.size
    alpha = guide.getchannel("A")
    for name, rule in rules.items():
        if not isinstance(rule,dict):
            raise ValueError(f"{name}: expected guide_visibility rule")
        keys, points = rule.get("layers"), rule.get("points")
        radius = rule.get("radius",1)
        if (not isinstance(keys,list) or not keys or not all(isinstance(k,str) and k in layers for k in keys)
                or not isinstance(points,list) or not points or type(radius) is not int or not 0 <= radius <= 3):
            raise ValueError(f"{name}: check guide layers, points and 0..3 px radius")
        for point in points:
            if (not isinstance(point,list) or len(point)!=2 or
                    not all(type(v) is int and 0 <= v < limit for v,limit in zip(point,(w,h)))
                    or alpha.getpixel(tuple(point)) < 128):
                raise ValueError(f"{name}: mark opaque guide pixels only")


def guide_visibility(guide, layers, rules):
    """Compare the neutral pose only. A different layer can fill the same silhouette."""
    if not layers:
        raise ValueError("Expected ordered layer masks")
    if rules != {}:
        validate_landmarks(guide, layers, rules)
    w,h = guide.size
    alpha = guide.getchannel("A").point(lambda a: 255 if a >= 128 else 0)
    covered = Image.new("L", (w,h))
    visible = {}
    for key in reversed(layers):
        raw = layers[key]
        if raw.size != guide.size or raw.mode != "L":
            raise ValueError("Guide needs native same-canvas alpha masks")
        mask = raw.point(lambda a: 255 if a >= 128 else 0)
        visible[key] = ImageChops.subtract(mask, covered)
        covered = ImageChops.lighter(covered, mask)
    lost = ImageChops.subtract(alpha, covered.filter(ImageFilter.MaxFilter(3)))
    result = dict(missing_px=lost.histogram()[255], missing_box=lost.getbbox(),
                  regions={}, failed=[], visual_review_required=True)
    for name, rule in rules.items():
        keys, points = rule["layers"], rule["points"]
        radius = rule.get("radius",1)
        misses = []
        for point in points:
            x,y = point
            box = (max(0,x-radius),max(0,y-radius),min(w,x+radius+1),min(h,y+radius+1))
            if any(visible[k].crop(box).getbbox() for k in keys):
                continue
            blockers = set()
            for k in keys:
                area = layers[k].crop(box).point(lambda a: 255 if a >= 128 else 0)
                for top, mask in visible.items():
                    if ImageChops.darker(area,mask.crop(box)).getbbox():
                        blockers.add(top)
            misses.append(dict(point=point, covered_by=sorted(blockers),
                               reason="occluded" if blockers else "not_at_guide_position"))
        result["regions"][name] = dict(total=len(points), misses=misses)
        if misses:
            result["failed"].append(name)
    return result


def _owners(layers, x, y, radius):
    """Yield the frontmost layer and location at each covered pixel, nearest first."""
    w,h = next(iter(layers.values())).size
    pixels = [(u,v) for v in range(max(0,y-radius), min(h,y+radius+1))
              for u in range(max(0,x-radius), min(w,x+radius+1))]
    for p in sorted(pixels, key=lambda q: (q[0]-x)**2+(q[1]-y)**2):
        for name in reversed(layers):
            if layers[name].getpixel(p) >= 128:
                yield name, p
                break


def bind_landmarks(layers, rules):
    """Bind each guide point to an actually visible rest pixel, not the canvas."""
    anchors = []
    for region, rule in rules.items():
        radius = rule.get("radius",1)
        for x,y in rule["points"]:
            match = next(((k,p) for k,p in _owners(layers,x,y,radius)
                          if k in rule["layers"]), None)
            if match is None:
                raise ValueError(f"{region}: no visible rest landmark near {(x,y)}")
            anchors.append((region, *match, radius))
    return anchors


def visibility_changes(layers, anchors, project):
    """Use transformed L masks in draw order. Occlusion can be intentional."""
    changes = []
    for region, key, source, radius in anchors:
        x,y = map(round, project(key, source))
        blockers = set()
        for top,p in _owners(layers,x,y,radius):
            if top == key:
                break
            if layers[key].getpixel(p) >= 128:
                blockers.add(top)
        else:
            changes.append(dict(region=region, layer=key, source=list(source), at=[x,y],
                                covered_by=sorted(blockers),
                                reason="occluded" if blockers else "missing_material"))
    return changes


def seam_widths(masks, pivots, parent, child):
    """Read the connected run through a joint, across the dominant limb axis."""
    x,y = map(round, pivots[child][:2])
    px,py = pivots[parent][:2]
    dx,dy = (1,0) if abs(y-py) >= abs(x-px) else (0,1)

    def span(mask):
        def solid(t):
            u,v = x+t*dx,y+t*dy
            return 0 <= u < mask.width and 0 <= v < mask.height and mask.getpixel((u,v))
        if not solid(0):
            raise ValueError("pivot outside joint material")
        lo = hi = 0
        while solid(lo-1):
            lo -= 1
        while solid(hi+1):
            hi += 1
        return lo,hi

    a,b = span(masks[parent])
    c,d = span(masks[child])
    return dict(axis="x" if dx else "y", offset_px=abs(a+b-c-d)/2,
                shared_px=min(b,d)-max(a,c)+1, widths=[b-a+1,d-c+1])


def check_structure(config, nodes, layers, pivots, label, angles=None):
    """Layers are in draw order. Check native masks, including behind clothing."""
    if not isinstance(config, dict) or not isinstance(config.get("joints"), dict) or not config["joints"]:
        raise ValueError("Set structure.joints for articulated contact checks")
    w, h = next(iter(layers.values())).size
    contacts = []
    for child, (radius, minimum) in config["joints"].items():
        if child not in nodes or not nodes[child]["parent"] or type(radius) is not int or radius < 0:
            raise ValueError(f"Invalid structure joint {child}")
        x, y = map(round, pivots[child][:2])
        box = (max(0, x-radius), max(0, y-radius), min(w, x+radius+1), min(h, y+radius+1))
        contacts.append((nodes[child]["parent"], child, box, minimum))
    result = inspect_layers(1, layers, contacts)
    if result["failed"]:
        pairs = ", ".join("/".join(f["pair"]) for f in result["failed"])
        raise ValueError(f"{label}: joint coverage failed {pairs} {result['failed']}")

    # Check actual visibility after all foreground layers, not just a nonempty file.
    required = config.get("visible", {})
    if not isinstance(required, dict) or not set(required) <= set(layers):
        raise ValueError("Invalid structure.visible layers")
    visible = {}
    covered = Image.new("L", (w, h))
    masks = {}
    for name in reversed(layers):
        layer = layers[name]
        alpha = layer if layer.mode == "L" else layer.getchannel("A")
        masks[name] = alpha.point(lambda a: 255 if a >= 128 else 0)
        if name in required:
            count = ImageChops.subtract(masks[name], covered).histogram()[255]
            minimum = required[name]
            if type(minimum) is not int or minimum < 1 or count < minimum:
                raise ValueError(f"{label}: {name} visible pixels {count}, expected at least {minimum}")
            visible[name] = count
        covered = ImageChops.lighter(covered, masks[name])

    # A seam can leak even when a different part of the same joint overlaps.
    solid = config.get("solid", {})
    if not isinstance(solid, dict):
        raise ValueError("Invalid structure.solid")
    for child, offsets in solid.items():
        if child not in config["joints"] or len(offsets) != 4 or not all(type(v) is int for v in offsets):
            raise ValueError(f"Invalid structure.solid box for {child}")
        x, y = map(round, pivots[child][:2])
        l, t, r, b = offsets
        box = (x+l, y+t, x+r, y+b)
        if not (0 <= x+l < x+r <= w and 0 <= y+t < y+b <= h):
            raise ValueError(f"{label}: invalid solid box {child} {box}")
        joint = ImageChops.lighter(masks[child].crop(box), masks[nodes[child]["parent"]].crop(box))
        if joint.getextrema()[0] == 0:
            raise ValueError(f"{label}: exposed gap at {child} in {box}")
    report = {"contacts": result["contacts"], "visible_pixels": visible}
    seams = config.get("seams", {})
    if not isinstance(seams, dict) or not seams.keys() <= config["joints"].keys():
        raise ValueError("Use configured child joints for structure.seams")
    for child, limits in seams.items():
        if (not isinstance(limits,list) or len(limits)!=2 or
                type(limits[0]) not in (float,int) or not 0 <= limits[0] <= max(w,h)
                or type(limits[1]) is not int or limits[1] < 1):
            raise ValueError(f"{child}: expected [maximum center offset, minimum shared width]")
        try:
            seam = seam_widths(masks, pivots, nodes[child]["parent"], child)
        except ValueError as exc:
            raise ValueError(f"{label}: {child} seam: {exc}") from exc
        if seam["offset_px"] > limits[0] or seam["shared_px"] < limits[1]:
            raise ValueError(f"{label}: {child} seam mismatch {seam} vs {limits}")
        report.setdefault("seams", {})[child] = seam
    if any("_hand" in node for node in nodes.values()):
        report["hands"] = check_hands(nodes, masks, pivots, label, angles)
    return report


def inspect_layers(frame, layers, contacts, crossings=()):
    """Contacts are (parent, child, box, minimum_pixels). Boxes are half-open.
    Crossings are (a,b), independent of whether either layer is drawn first.
    """
    if type(frame) is not int or frame < 1 or not layers:
        raise ValueError("Use a positive frame number and named layers")
    size = next(iter(layers.values())).size
    masks = {}
    for name, im in layers.items():
        if im.size != size or im.mode not in ("RGBA", "L"):
            raise ValueError(f"Expected aligned RGBA layers or L masks: {name}")
        alpha = im if im.mode == "L" else im.getchannel("A")
        masks[name] = alpha.point(lambda x: 255 if x >= 128 else 0)

    def overlap(a, b, box=None):
        if a == b or a not in masks or b not in masks:
            raise ValueError(f"Expected two distinct supplied layers: {a}, {b}")
        left, right = masks[a], masks[b]
        if box is not None:
            left, right = left.crop(box), right.crop(box)
        return ImageChops.darker(left, right)

    failed, examine, counts = [], [], []
    for a, b, box, minimum in contacts:
        x, y, r, s = box
        if (not all(type(t) is int for t in box) or not 0 <= x < r <= size[0]
                or not 0 <= y < s <= size[1] or type(minimum) is not int
                or not 0 < minimum <= (r-x)*(s-y)):
            raise ValueError(f"Invalid joint box or minimum for {a}, {b}")
        count = overlap(a, b, box).histogram()[255]
        entry = dict(pair=[a,b], box=list(box), pixels=count, minimum=minimum)
        counts.append(entry)
        if count < minimum:
            failed.append(entry)
    for a, b in crossings:
        box = overlap(a, b).getbbox()
        if box:
            examine.append(dict(pair=[a,b], box=list(box)))
    return dict(frame_1based=frame, contacts=counts, failed=failed, review=examine)
