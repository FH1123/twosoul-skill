"""Check native, transformed sprite layers before flattening a frame.

Call once per frame with individual alpha masks in the same camera space.
Contact failures block delivery. Crossings only mark regions for human review.
"""
from PIL import Image, ImageChops
from hands import check_hands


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
