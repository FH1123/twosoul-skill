"""Validate and pose a layered 2D skeleton. Angles are local, clockwise degrees."""
import argparse
import json
import hashlib
import math
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw
from layer_review import (appearance_review, check_structure, guide_visibility,
                          visibility_changes, visible_samples)
from hands import load_hands, select_hands
from proportions import check_bounds, verify_plan
import readability


def check(condition, message):
    if not condition:
        raise ValueError(message)


def load_image(folder, filename, size=None):
    path = (folder / filename).resolve()
    check(path.is_relative_to(folder), "Layer paths must stay inside the rig directory")
    with Image.open(path) as src:
        check(src.format == "PNG" and src.n_frames == 1, "Use single-frame PNGs")
        check(not size or src.size == size, f"Canvas mismatch in {filename}")
        image = src.convert("RGBA")
    check(image.getbbox(), f"Empty layer in {filename}")
    return image


def check_held_items(data, nodes):
    """Validate declared detachable props. Pixel ownership still needs visual review."""
    entries = data.get("held_items", [])
    check(isinstance(entries, list), "held_items must be a list")
    used = set()
    for entry in entries:
        check(isinstance(entry, dict) and isinstance(entry.get("empty_hand"), dict),
              "Each held item needs an empty_hand replacement")
        arm, hand, item = (entry.get(k) for k in ("forearm", "hand", "item"))
        free = entry["empty_hand"].get("id")
        check(all(isinstance(n, str) and n in nodes for n in (arm, hand, item))
              and isinstance(free, str) and free.strip() and free not in nodes
              and len({arm, hand, item}) == 3 and not used.intersection((arm, hand, item, free)),
              "Use separate forearm, hand, item and empty_hand cells for each attachment")
        used.update((arm, hand, item, free))
        check(nodes[hand]["parent"] == arm and nodes[item]["parent"] == hand,
              "Expected forearm -> hand -> item attachment")
        check(all(p["parent"] != item for p in nodes.values()),
              "Removing an item must not remove another layer")
    return entries


def read_rig(path):
    """All animation and assembly paths decode and validate the complete rig."""
    return _load_rig(path, None)


def read_rig_part(path, name):
    """Isolated direction previews only. Never hand a partial rig to the pose driver."""
    check(isinstance(name, str) and name, "Specify a single part ID")
    _, _, lookup = _load_rig(path, name)
    return lookup[name]


def _load_rig(path, preview_part):
    folder = path.resolve().parent
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    for key in ("version", "view", "facing"):
        check(isinstance(data.get(key), str) and data[key].strip(), f"Missing {key}")
    mode = data.setdefault("reference_mode", "exact")
    check(mode in ("parts", "design", "exact"), "reference_mode must be parts, design or exact")
    if mode == "parts":
        check("reference" not in data, "Omit reference in parts mode. Use design or exact to compare a reference")
        target = None
    else:
        check(data.get("reference"), "Missing reference. Use parts mode for a new assembly")
        target = load_image(folder, data["reference"]) if preview_part is None else None
    canvas = target.size if target is not None else None
    nodes = data["parts"]
    check(isinstance(nodes, list) and len(nodes) >= 2, "Need separate articulated parts")
    lookup = {part["id"]: part for part in nodes}
    check(len(lookup) == len(nodes), "Duplicate part IDs")
    check(sum(p["parent"] is None for p in nodes) == 1, "Need exactly one root")
    held = check_held_items(data, lookup)
    needed = set(lookup)
    if preview_part is not None:
        check(preview_part in lookup, "Unknown part")
        check(all(preview_part not in (entry["hand"], entry["forearm"]) for entry in held),
              "Choose the detached item, not its hand or forearm")
        # Keep all original separation and duplicate-art checks for the selected item.
        held = [entry for entry in held if entry["item"] == preview_part]
        needed = {preview_part}
        for entry in held:
            needed.update((entry["forearm"], entry["hand"]))
    for part in nodes:
        name = part["id"]
        check(isinstance(name, str) and name, "Invalid ID")
        seen = set()
        current = name
        while current is not None:
            check(current in lookup, f"Unknown parent {current}")
            check(current not in seen, f"Cycle at {current}")
            seen.add(current)
            current = lookup[current]["parent"]
        if name not in needed:
            continue
        part["image"] = load_image(folder, part["file"], canvas)
        canvas = part["image"].size
        pivot = part["pivot"]
        check(len(pivot) == 2 and all(type(n) is int and 0 <= n < s
              for n, s in zip(pivot, canvas)), f"Invalid pivot for {name}")
        check(part["image"].getchannel("A").getextrema()[0] == 0,
              f"Expected transparent background on {name}")
    for entry in held:
        free = entry["empty_hand"]
        free["image"] = load_image(folder, free["file"], canvas)
        check(free["image"].getchannel("A").getextrema()[0] == 0,
              "Expected transparent empty_hand layer")
        # IDs and positions alone cannot distinguish a copied grip from a new cell.
        images = [lookup[entry[k]]["image"] for k in ("forearm", "hand", "item")]
        images.append(free["image"])
        crops = [im.crop(im.getbbox()).convert("RGBa") for im in images]
        check(len({(im.size, im.tobytes()) for im in crops}) == len(images),
              "Duplicate artwork in held item or hand layers")
    if preview_part is None:
        load_hands(data, lookup, folder, canvas, load_image)
    return data, target, lookup


def place_layer(image, canvas, pivot, position, radians):
    """Use the same pixel-centre transform for isolated item choices and full poses."""
    a, b = pivot
    x, y = position
    c, s = math.cos(radians), math.sin(radians)
    # Pivots denote pixel centres. PIL samples at half-integer coordinates.
    x, y = x + .5, y + .5
    matrix = (c, s, a + .5 - c*x - s*y, -s, c, b + .5 + s*x - c*y)
    return image.transform(canvas, Image.Transform.AFFINE, matrix,
                           resample=Image.Resampling.NEAREST)


def pose(parts, angles, order=None, *, layers=None, world=None):
    """Return composed frame and world-space pivots; no bitmap deformation."""
    check(isinstance(angles, dict) and set(angles) <= set(parts), "Unknown pose joint")
    order = list(parts) if order is None else order
    check(len(order) == len(parts) and set(order) == set(parts), "Invalid drawing order")
    transforms = {}

    def resolve(name):
        if name not in transforms:
            part = parts[name]
            x, y = part["pivot"]
            parent = part["parent"]
            angle = angles.get(name, 0)
            check(type(angle) in (int, float) and math.isfinite(angle), "Invalid angle")
            theta = math.radians(angle)
            if parent is not None:
                px, py, t = resolve(parent)
                ax, ay = parts[parent]["pivot"]
                dx, dy = x - ax, y - ay
                x = px + math.cos(t) * dx - math.sin(t) * dy
                y = py + math.sin(t) * dx + math.cos(t) * dy
                theta += t
            transforms[name] = x, y, theta
        return transforms[name]

    w, h = parts[order[0]]["image"].size
    result = Image.new("RGBA", (w, h))
    for name in order:
        part = parts[name]
        x, y, t = resolve(name)
        layer = place_layer(part["image"], (w, h), part["pivot"], (x, y), t)
        bounds = layer.getbbox()
        check(bounds is not None, f"{name} disappeared")
        l, top, r, bottom = bounds
        check(l > 0 and top > 0 and r < w and bottom < h,
              f"{name} touches canvas edge, check padding")
        if layers is not None:
            layers[name] = layer.getchannel("A")
        result.alpha_composite(layer)
    if world is not None:
        world.update(transforms)
    return result, {name: [round(x, 3), round(y, 3)] for name, (x,y,_) in transforms.items()}


def skeleton_preview(frame, nodes, positions):
    """Overlay the actual joint chain in the three validation poses."""
    scale = max(1, min(6, 600 // max(frame.size)))
    preview = frame.resize((frame.width * scale, frame.height * scale),
                           Image.Resampling.NEAREST)
    draw = ImageDraw.Draw(preview)
    points = {name: tuple(round((value + .5) * scale - .5) for value in pt)
              for name, pt in positions.items()}
    for name, node in nodes.items():
        parent = node["parent"]
        if parent is not None:
            joint = [points[parent], points[name]]
            draw.line(joint, fill="#172236", width=4)
            draw.line(joint, fill="#46f2ee", width=2)
    for name, (x, y) in points.items():
        color = "#ff756a" if nodes[name]["parent"] is None else "#ffe761"
        draw.ellipse((x-3, y-3, x+3, y+3), fill=color, outline="#172236")
    return preview


def measure_body(data, nodes):
    """Measure the standing body in rest coordinates, ignoring nominated accessories."""
    target = data.get("body_height_px")
    check(type(target) is int and target > 0, "Use a positive integer body_height_px")
    skip = data.get("height_exclude", [])
    check(isinstance(skip, list) and set(skip) < set(nodes),
          "height_exclude must name existing layers and leave the body")
    boxes = [part["image"].getchannel("A").getbbox()
             for name, part in nodes.items() if name not in skip]
    top = min(b[1] for b in boxes)
    bottom = max(b[3] for b in boxes)
    measured = bottom - top
    check(measured == target,
          f"Standing body is {measured}px, expected {target}px. Check layers and grid")
    return {"body_height_px": measured, "body_rows_inclusive": [top, bottom-1],
            "height_exclude": skip}


def removal_checks(data, nodes, rendered):
    """Recompose from the same rig, first keeping the grip, then swapping hands."""
    grips = dict(nodes)
    empty = dict(nodes)
    shots = {}
    for i, entry in enumerate(data["held_items"]):
        hand, item = entry["hand"], entry["item"]
        shots[f"item-{i}"] = grips.pop(item)["image"]
        empty.pop(item)
        empty[hand] = {**nodes[hand], "image": entry["empty_hand"]["image"]}
    for key, full in rendered.items():
        sample = {} if key == "rest" else data["tests"][key]
        order = [n for n in sample.get("order", nodes) if n in grips]
        angles = {n: v for n, v in sample.get("angles", {}).items() if n in grips}
        bare, _ = pose(grips, angles, order)
        if key == "rest":
            check(bare.tobytes() != full.tobytes(), "Removing items has no visible effect at rest")
        shots[f"{key}-grip"] = bare
        shots[f"{key}-empty"], _ = pose(empty, angles, order)
    return shots


def checked_pose(data, nodes, key, evidence, masks=None, *, occlusion=None):
    sample = {} if key == "rest" else data["tests"][key]
    layers = {}
    nodes = select_hands(nodes, sample.get("hand_styles", {}))
    world = {}
    frame, points = pose(nodes, sample.get("angles", {}), sample.get("order"), layers=layers, world=world)
    if masks is not None:
        masks[key] = layers
    if "structure" in data:
        evidence[key] = check_structure(data["structure"], nodes, layers, points, key, sample.get('angles', {}))
    if occlusion is not None:
        # Compare the same hand variant in both poses, preserving neutral layer order.
        if sample.get("hand_styles"):
            neutral = {}
            pose(nodes, {}, layers=neutral)
        else:
            neutral = masks["rest"]
        anchors, hidden = visible_samples(neutral)
        def project(name, pt):
            x,y,t = world[name]
            px,py = nodes[name]["pivot"]
            u,v = pt[0]-px,pt[1]-py
            return x+math.cos(t)*u-math.sin(t)*v, y+math.sin(t)*u+math.cos(t)*v
        occlusion[key] = dict(samples=len(anchors), hidden_at_rest=hidden,
                              review=visibility_changes(layers,anchors,project))
    return frame, points


def verify(path, out, view, facing, *, background=None, ground_y=None, center_x=None):
    check(not out.exists(), "Use a new output directory")
    check((view, facing) == ("side", "right"),
          "Unsupported view or facing. PixelMotion currently supports side/right only.")
    data, target, nodes = read_rig(path)
    check(data["view"] == view and data["facing"] == facing,
          "Rig view or facing differs from the requested game view")
    base = None
    measured = None
    if "proportions" in data:
        size = next(iter(nodes.values()))["image"].size
        parts = [dict(part, at=part["source"]["at"]) for part in nodes.values()]
        plan = verify_plan(dict(data, canvas=list(size), parts=parts), data["proportions"])
        if "guide" in plan:
            check(target is not None and hashlib.sha256((path.parent/data["reference"]).read_bytes()).hexdigest()
                  == plan["guide"]["sha256"].lower(), "Recheck native guide SHA-256")
        measured = check_bounds(plan, {k: p["image"].getchannel("A").getbbox()
                                        for k,p in nodes.items()})
        base = Image.new("RGBA", size)
        for name, part in nodes.items():
            if name in plan["base_layers"]:
                base.alpha_composite(part["image"])
    structure, masks = {}, {}
    rest, pivots = checked_pose(data, nodes, "rest", structure, masks)
    rules = data.get("structure", {}).get("guide_visibility", {})
    check(target is not None or not rules, "guide_visibility needs a native guide")
    changed = None
    if target is not None:
        delta = ImageChops.difference(rest.convert("RGBa"), target.convert("RGBa"))
        changed = delta.getbbox(alpha_only=False)
        if data["reference_mode"] == "exact":
            check(not changed, "Rest pose does not match visible reference pixels")
    rendered = {"rest": rest}
    report = {"version": data["version"], "view": view, "facing": facing,
              "joints": {"rest": pivots}, "reference_mode": data["reference_mode"],
              "reference_compared": target is not None,
              "reference_difference_box": list(changed) if changed else None,
              "structure": structure,
              "review_required": ["side-right neutral stance", "part completeness", "pose range", "contacts", "silhouette",
                                  "chin, collar and shoulder clearance", "limb proportions and support"]}
    if "structure" not in data:
        report["review_required"].append("No structure configuration: joint coverage not measured")
    if measured is not None:
        report["proportions"] = dict(sha256=data["proportions"]["sha256"], measured=measured,
                                     base_layers=data["base_layers"])
        report["review_required"].append("base.png vs rest.png: support, silhouette and occlusion")
    else:
        report["review_required"].append("No pre-artwork plan: proportions not verified")
    if "body_height_px" in data or "height_exclude" in data:
        report.update(measure_body(data, nodes))
    report["occlusion"] = {}
    for key in ("fold", "reach"):
        sample = data["tests"][key]
        angles = sample["angles"]
        check(any(nodes[k]["parent"] is not None and v % 360 for k,v in angles.items()),
              f"{key} needs a non-root rotation")
        frame, positions = checked_pose(data, nodes, key, structure, masks, occlusion=report["occlusion"])
        check(all(frame.tobytes() != other.tobytes() for other in rendered.values()),
              f"No distinct visible pose for {key}")
        rendered[key] = frame
        report["joints"][key] = positions
    checks = {}
    if data.get("held_items"):
        checks = removal_checks(data, nodes, rendered)
        report["review_required"].extend(["item alone without fingers", "grip without item",
                                          "empty hand and wrist", "restored attachment"])
    out.mkdir(parents=True, exist_ok=False)
    body = [part["image"].getbbox() for k,part in nodes.items() if k not in data.get("height_exclude", [])]
    anchor = (round(pivots[next(k for k,p in nodes.items() if p["parent"] is None)][0]),
              max(b[3] for b in body))
    review = readability.inspect(rendered, anchor, out, masks=masks, background=background,
                                 ground_y=ground_y, center_x=center_x,
                                 parents={k: p["parent"] for k,p in nodes.items()},
                                 focus=data.get("structure", {}).get("distinguish"))
    report["readability"] = readability.summary(review)
    report["review_required"].append("Native rest.png and game-distance scene.png first. Check readability.json.")
    if base is not None:
        base.save(out / "base.png")
    for name, frame in checks.items():
        frame.save(out / (name + ".png"))
    if target is not None:
        report["appearance"] = appearance_review(target, rest)
        if report["appearance"]["review"]:
            report["review_required"].append("Inspect unmarked and marked differences in appearance.review")
        visibility = guide_visibility(target, masks["rest"], rules)
        report["guide_visibility"] = visibility
        if not rules:
            report["review_required"].append("No guide landmarks: internal occlusion not checked")
        comparison = Image.new("RGBA", (2*target.width + 2, target.height))
        comparison.paste(target, (0, 0))
        comparison.paste(rest, (target.width + 2, 0))
        comparison.save(out / "reference-vs-rest.png")
    for name, frame in rendered.items():
        frame.save(out / (name + ".png"))
        overlay = skeleton_preview(frame, nodes, report["joints"][name])
        overlay.save(out / (name + "-joints.png"))
    (out / "joints.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    if target is not None and visibility["failed"]:
        raise ValueError(f"Guide visibility failed: {visibility['failed']}. Inspect {out / 'joints.json'} "
                         "and reference-vs-rest.png before delivery")
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("rig", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--view", choices=("side",), default="side")
    cli.add_argument("--facing", choices=("right",), default="right")
    readability.camera_options(cli)
    args = cli.parse_args()
    try:
        report = verify(args.rig, args.out, args.view, args.facing, background=args.background,
                        ground_y=args.ground_y, center_x=args.center_x)
        print(json.dumps(report["readability"]))
        print("Preview only. Review the assembled pose, parts, range and contacts before animating.")
    except (KeyError, TypeError, OSError, ValueError, OverflowError) as exc:
        cli.error(str(exc))
