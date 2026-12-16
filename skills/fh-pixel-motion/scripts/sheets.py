"""Import one or more sparse, transparent part sheets into a side-view rig."""
import argparse
import hashlib
import json
import math
from pathlib import Path

from PIL import Image
from layer_review import validate_landmarks

from proportions import check_bounds, freeze, verify_plan
from rig import check, check_held_items, load_image, verify
from sheet_regions import separate
from readability import camera_options


def pair(value, low, high, name):
    check(isinstance(value, list) and len(value) == 2 and
          all(type(n) is int and low <= n <= high for n in value),
          f"{name} needs two integers in [{low}, {high}]")
    return value


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def native_guide(layout, folder):
    guide = layout.get("guide")
    check(isinstance(guide, dict) and isinstance(guide.get("file"), str)
          and isinstance(guide.get("sha256"), str), "New plan needs guide.file and guide.sha256")
    image = load_image(folder, guide["file"], tuple(layout["canvas"]))
    check(image.getchannel("A").getextrema() == (0,255), "Use a transparent native guide")
    check(digest(folder / guide["file"]) == guide["sha256"].lower(), "Native guide SHA-256 mismatch")
    return image


def unpack(path, out, art_reference=None, plan_path=None, *, background=None, ground_y=None, center_x=None):
    """Use explicit cell IDs and layer order. Never infer joints from a flat pose."""
    check(not out.exists(), "Choose a new output folder")
    folder = path.resolve().parent
    spec = json.loads(path.read_text(encoding="utf-8-sig"))
    guide = native_guide(spec, folder) if "guide" in spec else None
    if guide is not None:
        check(plan_path is not None, "Supply --plan for a guided assembly")
    check("proportions" not in spec, "Use --plan with the pre-artwork proportions file")
    if plan_path is not None:
        record = json.loads(plan_path.read_text(encoding="utf-8-sig"))
        plan = verify_plan(spec, record)
        spec["proportions"] = record
    check(spec.get("reference_mode", "parts") == "parts" and "reference" not in spec,
          "Use a parts manifest without a flattened reference")
    width, height = pair(spec.pop("canvas"), 1, 8192, "canvas")
    sheets = spec.pop("sheets")
    check(isinstance(sheets, list) and sheets, "Missing sheets")
    # Compare with the digest recorded when the generator returned each page.
    # Hashes detect substituted files. They cannot identify the drawing method.
    reference_hash = None
    if art_reference is not None:
        with Image.open(art_reference) as ref:
            ref.verify()
        reference_hash = digest(art_reference)
        check(reference_hash == str(spec.get("art_reference_sha256", "")).lower(),
              "Missing or mismatched art_reference_sha256. Check the original reference")
        spec["art_reference_sha256"] = reference_hash
        check("held_items" in spec, "Declare held_items for generated pages, [] if none")
        check("structure" in spec, "Declare structure.joints for generated pages")
    else:
        check("art_reference_sha256" not in spec and
              not any("generated_sha256" in page for page in sheets),
              "Supply --art-reference to check generated pages")
    tiles = {}
    sources = set()
    for sheet in sheets:
        file = sheet["file"]
        source = (folder / file).resolve()
        check(source not in sources, f"Repeated sheet: {file}")
        sources.add(source)
        cols, rows = pair(sheet["grid"], 1, 9, "grid")
        check(cols * rows <= 9, f"{file}: grid may contain at most 9 cells")
        cells = sheet["cells"]
        check(isinstance(cells, list) and len(cells) == rows * cols and any(cells),
              f"{file}: specify 1 to 9 cells, using null for blank slots")
        image = load_image(folder, file)
        page_hash = digest(source)
        if guide is not None:
            check(page_hash != spec["guide"]["sha256"].lower(), "Never use the guide as a part sheet")
        if reference_hash:
            check(page_hash != reference_hash, f"{file}: cannot use the player reference as a sheet")
            check(page_hash == str(sheet.get("generated_sha256", "")).lower(),
                  f"{file}: missing or mismatched generated_sha256. Use the original generated page")
        page_scale = sheet.get("source_scale", 1)
        check(type(page_scale) in (float, int) and math.isfinite(page_scale) and page_scale >= 1,
              f"{file}: source_scale must be at least 1")
        axes = sheet.get("fit_axis", {})
        check(isinstance(axes, dict) and all(k in cells and v in ("width","height")
              for k,v in axes.items()), f"{file}: fit_axis maps cell IDs to width or height")
        check("seeds" in sheet or "alpha_floor" not in sheet, "alpha_floor needs explicit seeds")
        regions = (separate(image, cells, sheet["seeds"], sheet.get("alpha_floor", 1))
                   if "seeds" in sheet else None)
        # Generated dimensions (e.g. 1024) may not be divisible by three.
        xs = [round(i * image.width / cols) for i in range(cols+1)]
        ys = [round(i * image.height / rows) for i in range(rows+1)]
        for i, name in enumerate(cells):
            scale = page_scale
            where = f"{file} cell {i+1}"
            origin = {"sheet": file, "sheet_sha256": page_hash, "source_scale": scale, "cell": i+1}
            if regions is None:
                row, col = divmod(i, cols)
                x, y = xs[col], ys[row]
                tile = image.crop((x, y, xs[col+1], ys[row+1]))
                box = tile.getchannel("A").getbbox()
                if name is None:
                    check(box is None, f"{where}: unexpected art in blank slot")
                    continue
                check(box, f"{where}: empty part {name}")
                l, t, r, b = box
                check(l > 0 and t > 0 and r < tile.width and b < tile.height,
                      f"{where}: {name} touches grid edge. Inspect the original with sheet_regions.py.")
                art = tile.crop(box)
                origin["box"] = [x+l, y+t, x+r, y+b]
            else:
                if name is None:
                    continue
                art, box = regions[i]
                origin.update(box=box, seed=sheet["seeds"][i], alpha_floor=sheet.get("alpha_floor", 1))
            check(isinstance(name, str) and name.strip() and name not in tiles,
                  f"{where}: missing or duplicate part ID")
            if name in axes:
                check(guide is not None and name in plan["parts"],
                      f"{name}: fit_axis needs a planned part and native guide")
                axis = int(axes[name] == "height")
                scale = art.size[axis] / plan["parts"][name]["size"][axis]
                check(scale >= 1, f"{name}: source too small, regenerate at native resolution or higher")
                origin.update(source_scale=scale, fit_axis=axes[name])
            if scale != 1:
                size = (round(art.width / scale), round(art.height / scale))
                check(min(size) > 0, f"{where}: part too small at this scale")
                art = art.resize(size, Image.Resampling.NEAREST)
                check(art.getbbox(), f"{where}: part vanished at this scale")
            tiles[name] = art, origin

    parts = list(spec["parts"])
    check(plan_path is not None or not (art_reference is not None or "base_layers" in spec
          or any("size" in part for part in parts)),
          "Supply --plan from the pre-artwork layout for a new character")
    entries = check_held_items(spec, {p["id"]: p for p in parts})
    # Alternative hands have their own source cell but never draw over the grip.
    parts.extend(entry["empty_hand"] for entry in entries)
    for hand in spec.get("hands", {}).values():
        parts.extend(hand.get("variants", {}).values())
    check(len(parts) == len(tiles) and {p["id"] for p in parts} == set(tiles),
          "Parts must match all sheet IDs exactly once, in back-to-front order")
    check("tests" in spec and all(k in spec["tests"] for k in ("fold", "reach")),
          "Specify fold and reach before assembly")
    bounds = {}
    for i, part in enumerate(parts):
        name = part["id"]
        tile, origin = tiles[name]
        x, y = pair(part.pop("at"), 0, max(width, height), f"{name}.at")
        check(x + tile.width <= width and y + tile.height <= height,
              f"{name} would be clipped on the assembly canvas")
        part.update(file=f"layer-{i:03}.png", source=origin)
        origin["at"] = [x, y]
        l, t, r, b = tile.getchannel("A").getbbox()
        bounds[name] = [x+l, y+t, x+r, y+b]

    if plan_path is not None:
        check_bounds(plan, bounds)

    spec["reference_mode"] = "parts"
    out.mkdir(parents=True)
    if guide is not None:
        (out/"guide.png").write_bytes((folder/spec["guide"]["file"]).read_bytes())
        spec.update(reference_mode="design", reference="guide.png")
    for part in parts:
        layer = Image.new("RGBA", (width, height))
        layer.paste(tiles[part["id"]][0], tuple(part["source"]["at"]))
        layer.save(out / part["file"])
    rig = out / "rig.json"
    rig.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf8")
    return verify(rig, out / "check", "side", "right", background=background,
                  ground_y=ground_y, center_x=center_x)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("manifest", type=Path)
    operation = cli.add_mutually_exclusive_group(required=True)
    operation.add_argument("--freeze", type=Path, help="Save pre-artwork geometry in a new plan file")
    operation.add_argument("--out", type=Path)
    cli.add_argument("--plan", type=Path, help="Compare with this saved pre-artwork plan")
    cli.add_argument("--art-reference", type=Path,
                     help="Record the reference digest and check original generated page digests")
    camera_options(cli)
    args = cli.parse_args()
    try:
        if args.freeze:
            check(not args.plan and not args.art_reference, "Freeze before importing any artwork")
            layout = json.loads(args.manifest.read_text(encoding="utf-8-sig"))
            guide = native_guide(layout, args.manifest.resolve().parent)
            validate_landmarks(guide, {p["id"] for p in layout["parts"]},
                               layout.get("structure", {}).get("guide_visibility"))
            record = freeze(layout, args.freeze)
            print("Planned", len(record["plan"]["parts"]), "layers:", args.freeze)
            raise SystemExit(0)
        result = unpack(args.manifest, args.out, args.art_reference, args.plan, background=args.background,
                        ground_y=args.ground_y, center_x=args.center_x)
        print(json.dumps(result["readability"]))
        print("Assembly needs visual review:", args.out / "check" / "rest.png")
        if "body_height_px" in result:
            print("Body height (px):", result["body_height_px"])
    except (KeyError, TypeError, OSError, ValueError, OverflowError) as exc:
        cli.error(str(exc))
