"""Freeze per-character rest geometry before artwork and compare actual layers at 1x."""
import hashlib
import json


def require(ok, message):
    if not ok:
        raise ValueError(message)


def pair(value, label):
    require(isinstance(value, list) and len(value) == 2 and
            all(type(v) is int for v in value), f"{label} needs two integer pixels")
    return value


def signature(plan):
    raw = json.dumps(plan, sort_keys=True, separators=(",", ":")).encode("utf8")
    return hashlib.sha256(raw).hexdigest()


def check_contacts(nodes, joints):
    """Reject impossible contacts before painting. The real masks still need testing."""
    require(isinstance(joints, dict), "Expected structure.joints keyed by child layer")
    for name, spec in joints.items():
        radius, minimum = pair(spec, f"joint {name}")
        require(name in nodes and nodes[name]["parent"] in nodes and radius >= 0 and minimum >= 1,
                f"{name}: invalid planned contact")
        child = nodes[name]
        parent = nodes[child["parent"]]
        capacity = 1
        for i, center in enumerate(child["pivot"]):
            lo = max(center-radius, child["at"][i], parent["at"][i])
            hi = min(center+radius+1, child["at"][i]+child["size"][i],
                     parent["at"][i]+parent["size"][i])
            capacity *= max(0, hi-lo)
        require(capacity >= minimum,
                f"{name}: planned contact with {child['parent']} covers at most {capacity}px, "
                f"needs {minimum}px. Check pivot and hidden overlap before painting.")


def design(layout):
    """Read geometry only. Never derive the expected sizes from the generated page."""
    width, height = pair(layout["canvas"], "canvas")
    require(1 <= width <= 8192 and 1 <= height <= 8192, "Invalid plan canvas")
    parts = layout["parts"]
    require(isinstance(parts, list) and len(parts) >= 2, "Plan at least two separate layers")
    ids = [p["id"] for p in parts]
    require(all(isinstance(k, str) and k.strip() for k in ids) and len(set(ids)) == len(ids),
            "Plan needs distinct part IDs")
    base = layout.get("base_layers")
    require(isinstance(base, list) and base and len(set(base)) == len(base) and
            set(base) <= set(ids), "List the underlying body in base_layers")
    plan = {"canvas": [width, height], "base_layers": base, "parts": {}}
    if "guide" in layout:
        guide = layout["guide"]
        require(isinstance(guide,dict) and isinstance(guide.get("file"),str)
                and guide["file"] and isinstance(guide.get("sha256"),str)
                and len(guide["sha256"]) == 64, "Supply the native guide file and SHA-256")
        plan["guide"] = guide
    for part in parts:
        name = part["id"]
        parent = part["parent"]
        x, y = pair(part.get("at"), name + ".at")
        w, h = pair(part.get("size"), name + ".size")
        px, py = pair(part.get("pivot"), name + ".pivot")
        tol = part.get("tolerance_px", 1)
        require(type(tol) is int and tol >= 0, f"{name}: invalid pixel tolerance")
        require(w > 0 and h > 0 and 0 < x < x+w < width and 0 < y < y+h < height,
                f"{name}: allow transparent padding on the planned canvas")
        require(0 <= px < width and 0 <= py < height, f"{name}: pivot outside planned canvas")
        plan["parts"][name] = dict(parent=parent, at=[x,y], size=[w,h],
                                   pivot=[px,py], tolerance_px=tol)
    nodes = plan["parts"]
    roots = [k for k in nodes if nodes[k]["parent"] is None]
    require(len(roots) == 1 and roots[0] in base, "Include the single root in base_layers")
    for name in nodes:
        seen = set()
        key = name
        while key is not None:
            require(key in nodes and key not in seen, f"{name}: unknown parent or cycle")
            seen.add(key)
            key = nodes[key]["parent"]
    if "structure" in layout:
        structure = layout["structure"]
        require(isinstance(structure, dict), "Expected structure with planned joint contacts")
        if "joints" in structure:
            check_contacts(nodes, structure["joints"])
            plan["joints"] = structure["joints"]
        if "seams" in structure:
            plan["seams"] = structure["seams"]
        if "guide_visibility" in structure:
            rules = structure["guide_visibility"]
            require(isinstance(rules,dict) and rules and "guide" in plan,
                    "Set a guide and nonempty guide_visibility")
            plan["guide_visibility"] = rules
    if "body_height_px" in layout or "height_exclude" in layout:
        exclude = layout.get("height_exclude", [])
        require(isinstance(exclude, list) and set(exclude) < set(nodes), "Invalid height_exclude")
        body = [p for k,p in nodes.items() if k not in exclude]
        top = min(p["at"][1] for p in body)
        sole = max(p["at"][1]+p["size"][1] for p in body)
        target = layout.get("body_height_px")
        require(type(target) is int and target == sole-top,
                f"Plan body is {sole-top}px, expected {target}px. Check crown, soles and exclusions.")
        plan.update(body_height_px=target, height_exclude=sorted(exclude))
    return plan


def freeze(layout, output):
    plan = design(layout)
    record = dict(schema=1, plan=plan, sha256=signature(plan))
    output.parent.mkdir(exist_ok=True, parents=True)
    with output.open("x", encoding="utf8") as stream:
        json.dump(record, stream, ensure_ascii=False, indent=2)
    return record


def verify_plan(layout, record):
    require(isinstance(record, dict) and record.get("schema") == 1 and
            record.get("sha256") == signature(record.get("plan")),
            "Invalid or changed proportions plan")
    live = design(layout)
    expected = record["plan"]
    require(isinstance(expected, dict) and isinstance(expected.get("parts"), dict),
            "Invalid proportions plan contents")
    if "joints" not in expected:
        live.pop("joints", None)
    if live != expected:
        changed = [k for k in set(live["parts"]) | set(expected["parts"])
                   if live["parts"].get(k) != expected["parts"].get(k)]
        where = ", ".join(sorted(changed)) or "canvas, joint checks, base layers or body height"
        raise ValueError(f"Layout changed since planning: {where}. Check the original plan.")
    return expected


def check_bounds(plan, bounds):
    """Compare each rest rectangle with the pre-artwork plan. Do not warp to fit."""
    problems = []
    measured = {}
    for name, item in plan["parts"].items():
        left, top, right, bottom = bounds[name]
        size = [right-left, bottom-top]
        measured[name] = {"at": [left, top], "size": size}
        tol = item["tolerance_px"]
        for field in ("at", "size"):
            got, wanted = measured[name][field], item[field]
            if any(abs(a-b) > tol for a,b in zip(got, wanted)):
                problems.append(f"{name}.{field} measured {got}, planned {wanted} (+/-{tol}px)")
    require(not problems, "Rest proportions: " + " | ".join(problems) +
            ". Check sheet scale, trimming and placement. Do not stretch individual layers.")
    return measured
