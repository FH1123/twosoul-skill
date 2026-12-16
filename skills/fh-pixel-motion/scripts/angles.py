"""Build an isolated pixel-prop direction sheet, then resolve one choice from its source."""
import argparse
import base64
import hashlib
import io
import json
import math
from pathlib import Path
import re
import unicodedata

from PIL import Image, ImageDraw, ImageOps

from rig import check, place_layer, read_rig_part

TEMPLATE = Path(__file__).resolve().parents[1] / "assets" / "angles.html"
STEP = 30
COUNT = 12
CARD, PAD, ART = 208, 12, 160
INSET = 4
USABLE = ART - 2*INSET
NEAREST = Image.Resampling.NEAREST
LINE_ALPHA = [0] + [max(112, a) for a in range(1, 256)]


def wrap(degrees):
    check(type(degrees) in (float, int) and math.isfinite(degrees), "Expected finite degrees")
    return round(degrees % 360, 8) % 360


def signed(degrees):
    return wrap(degrees + 180) - 180


def source_direction(degrees, axis):
    if axis is None:
        return wrap(degrees)
    x0, y0, x1, y1 = axis
    check((x0, y0) != (x1, y1), "Use two distinct points on the source image")
    return wrap(math.degrees(math.atan2(x1 - x0, y0 - y1)))


def choose(number=None, between=None, degrees=None, nudge=0):
    """Numbers are stable, including the half-step between the last and first."""
    check(sum(x is not None for x in (number, between, degrees)) == 1, "Choose one direction")
    if number is not None:
        check(type(number) is int and 1 <= number <= COUNT, "Number must be 1 to 12")
        degrees = (number - 1) * STEP
    elif between is not None:
        a, b = between
        check(all(type(k) is int and 1 <= k <= COUNT for k in between)
              and (a - b) % COUNT in (1, COUNT - 1), "Use neighbouring numbers from 1 to 12")
        start = a if (b - a) % COUNT == 1 else b
        degrees = (start - 1) * STEP + STEP // 2
    return wrap(degrees + nudge)


def label(deg):
    n = int(deg // STEP) + 1
    if deg % STEP == 0:
        return str(n)
    if deg % STEP == STEP // 2:
        return f"{n}-{n % COUNT + 1}"
    return None


def reply_direction(value):
    """Resolve only a short direction token. Do not guess from free-form player messages."""
    check(0 < len(value) <= 64, "Use only the direction part of the reply")
    token = re.sub(r"\s+", "", unicodedata.normalize("NFKC", value)).rstrip("。.!！")
    token = re.sub(r"^(?:装备)?(?:选择|选|用)?", "", token)
    stated = re.search(r"\((\d+(?:\.\d+)?)(?:度|°)\)$", token)
    if stated:
        token = token[:stated.start()]
    if degree := re.fullmatch(r"([+-]?\d+(?:\.\d+)?)(?:度|°)", token):
        target = wrap(float(degree[1]))
    else:
        names = ("十二", "十一", "十", "九", "八", "七", "六", "五", "四", "三", "二", "一")
        for n, name in enumerate(names):
            token = token.replace(name, str(COUNT-n))
        if single := re.fullmatch(r"第?(\d{1,2})(?:号|个|格)?", token):
            target = choose(number=int(single[1]))
        elif pair := (re.fullmatch(r"(\d{1,2})号?(?:和|与|跟|、)(\d{1,2})号?的?(?:中间|之间)(?:那个)?", token)
                      or re.fullmatch(r"(\d{1,2})[-–—](\d{1,2})", token)):
            target = choose(between=(int(pair[1]), int(pair[2])))
        else:
            raise ValueError("Specify a number, two adjacent numbers with 中间, or explicit degrees")
    check(not stated or target == wrap(float(stated[1])), "Number and degrees disagree")
    return target


def read_png(path):
    with Image.open(path) as im:
        check(im.format == "PNG" and im.n_frames == 1, "Use a single-frame transparent PNG")
        check(im.width * im.height <= 4096**2, "Use a native-size sprite layer")
        return im.convert("RGBA")


def source(args):
    """Keep the original pivot even when trimming a mostly empty rig canvas."""
    if args.rig:
        check(args.part and args.pivot is None, "Use --part with the rig's original pivot")
        part = read_rig_part(args.rig, args.part)
        layer, pivot = part["image"], part["pivot"]
    else:
        check(not args.part, "--part requires --rig")
        layer, pivot = read_png(args.image), args.pivot
    alpha = layer.getchannel("A")
    box = alpha.getbbox()
    check(box and alpha.getextrema()[0] == 0, "Use an isolated item on a transparent background")
    if pivot is None:
        pivot = [(box[0] + box[2]) // 2, (box[1] + box[3]) // 2]
    check(all(0 <= v < s for v, s in zip(pivot, layer.size)), "Pivot outside source canvas")
    if args.axis:
        check(all(0 <= v < s for v, s in zip(args.axis, layer.size * 2)), "Axis outside canvas")
    crop = layer.crop(box)
    # Do not carry invisible RGB data from a larger source into the portable sheet.
    crop.paste((0, 0, 0, 0), mask=crop.getchannel("A").point([255] + [0]*255))
    meta = dict(schema=1, part=args.part, source_cw=source_direction(args.source_deg, args.axis),
                size=list(layer.size), crop_origin=list(box[:2]), pivot=list(pivot),
                native_crop_size=list(crop.size))
    return crop, meta


def rotate(crop, meta, target):
    """Rotate at 1:1. Allocate the transformed bounds, even for a distant pivot."""
    px, py = (p - d for p, d in zip(meta["pivot"], meta["crop_origin"]))
    angle = math.radians(signed(target - meta["source_cw"]))
    if angle == 0:
        return crop, [px, py]
    c, s = math.cos(angle), math.sin(angle)
    corners = [(x*c-y*s, x*s+y*c) for x in (-px-.5, crop.width-px-.5)
               for y in (-py-.5, crop.height-py-.5)]
    # Keep integer translations to match the original pixel-centre sampling in pose().
    xs, ys = zip(*corners)
    x0, y0 = math.floor(min(xs))-1, math.floor(min(ys))-1
    size = math.ceil(max(xs))-x0+2, math.ceil(max(ys))-y0+2
    check(math.prod(size) <= 2 * 4100**2, "Rotated native layer exceeds the available pixel budget")
    layer = place_layer(crop, size, (px, py), (-x0, -y0), angle)
    box = layer.getchannel("A").getbbox()
    check(box and min(box[:2]) > 0 and box[2] < layer.width and box[3] < layer.height,
          "Item vanished or reached the edge. Check source and pivot.")
    return layer.crop(box), [-x0 - box[0], -y0 - box[1]]


def png(im):
    buffer = io.BytesIO()
    im.save(buffer, format="PNG")
    return buffer.getvalue()


# Bitmap labels keep identical spacing on machines without installed fonts.
GLYPHS = dict(zip("0123456789-", ("75557", "26227", "71747", "71717", "55711",
                                 "74717", "74757", "71111", "75757", "75717", "00700")))
GLYPHS["°"] = "25200"
GLYPHS["."] = "00002"


def digits(draw, pos, value, scale, color, right=False):
    x, y = pos
    if right:
        x -= (4*len(value)-1) * scale
    for ch in value:
        for row, bits in enumerate(GLYPHS[ch]):
            for col in range(3):
                if int(bits) & (4 >> col):
                    a, b = x + col*scale, y + row*scale
                    draw.rectangle((a, b, a+scale-1, b+scale-1), fill=color)
        x += 4 * scale


def sheet_image(tiles, offset=0, *, close_choices=False):
    card_w, card_h = CARD, CARD + 8
    cols, rows = (3, 1) if close_choices else (4, 3)
    board = Image.new("RGB", (cols*(card_w+PAD)+PAD, rows*(card_h+PAD)+PAD), "#0d1424")
    draw = ImageDraw.Draw(board)
    degrees = list(tiles) if close_choices else range(offset, 360, STEP)
    for i, deg in enumerate(degrees):
        x, y = PAD+(i % cols)*(card_w+PAD), PAD+(i // cols)*(card_h+PAD)
        current = close_choices and i == 1
        draw.rounded_rectangle((x, y, x+card_w-1, y+card_h-1), 10,
                               fill="#23344c", outline="#80efe0" if current else "#394c64",
                               width=3 if current else 1)
        code = label(deg)
        if code:
            digits(draw, (x+16, y+12), code, 4, "#80efe0")
        degree_text = f"{deg:.8f}".rstrip("0").rstrip(".") + "°"
        digits(draw, (x+card_w-16, y+15), degree_text, 3, "#e1e9fa", right=True)
        draw.line((x+14, y+42, x+card_w-15, y+42), fill="#394e69")
        tile = tiles[deg]
        board.paste(tile, (x+(card_w-tile.width)//2, y+44+(card_h-44-tile.height)//2), tile)
    return board


def coverage_tile(work, delta):
    """Render fine lines on a padded 3x preview surface, independent of rig sampling."""
    tile = work.rotate(-delta, resample=Image.Resampling.BILINEAR, expand=True)
    box = tile.getbbox()
    check(box, "No visible preview. Check source transparency.")
    tile = tile.crop(box)
    size = tuple(max(1, round(v/3)) for v in tile.size)
    tile = tile.resize(size, Image.Resampling.BOX)
    tile.putalpha(tile.getchannel("A").point(LINE_ALPHA))
    return tile


def thumbnails(crop, meta, angles):
    """Use one fit for the main, half-step and nearby views. Never rotate huge originals."""
    # The diagonal bounds every rotation. Allow one extra pixel for coverage on each side.
    span = math.ceil(math.hypot(*crop.size))
    zoom = (USABLE-2)/span
    if zoom >= 1:
        zoom = int(zoom)
    work = None
    tiles = {}
    for d in angles:
        tile = None
        if zoom >= 1 and min(crop.size) > 1:
            # Preserve crisp integer-scaled pixel art unless a thin stroke breaks up.
            native, _ = rotate(crop, meta, d)
            if all(all(axis) for axis in native.getprojection()):
                tile = native.resize(tuple(v*zoom for v in native.size), NEAREST)
        if tile is None:
            if work is None:
                # Make only one bounded working copy. BOX accounts for narrow diagonal strokes.
                size = tuple(max(1, round(v * 3*zoom)) for v in crop.size)
                resample = Image.Resampling.BOX if zoom < 1/3 else NEAREST
                work = ImageOps.expand(crop.resize(size, resample), 1)
            tile = coverage_tile(work, signed(d - meta["source_cw"]))
        check(max(tile.size) <= USABLE, "Preview would cross the cell margin")
        frame = Image.new("RGBA", (ART, ART))
        frame.paste(tile, ((ART-tile.width)//2, (ART-tile.height)//2))
        tiles[d] = frame
    return tiles


def make_sheet(args):
    check(not args.out.exists(), "Choose a new output directory")
    crop, meta = source(args)
    raw = png(crop)
    meta["layer_sha256"] = hashlib.sha256(raw).hexdigest()
    meta["directions"] = {str(i+1): i * STEP for i in range(COUNT)}
    tiles = thumbnails(crop, meta, range(0, 360, STEP//2 if args.full else STEP))
    picture = png(sheet_image(tiles))
    meta["board_sha256"] = hashlib.sha256(picture).hexdigest()
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out/"layer.png").write_bytes(raw)
    (args.out/"angles.png").write_bytes(picture)
    (args.out/"angles.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf8")
    if args.full:
        write_extras(tiles, args.out)
    return meta


def write_extras(tiles, out):
    art = [base64.b64encode(png(tile)).decode("ascii") for tile in tiles.values()]
    html = TEMPLATE.read_text(encoding="utf8").replace("/*TILES*/", json.dumps(art))
    sheet_image(tiles, STEP//2).save(out/"between.png")
    (out/"angles.html").write_text(html, encoding="utf8")


def make_extras(args):
    """Add optional outputs in a new folder. Never invalidate a recorded sheet."""
    crop, meta = reopen(args.sheet)
    tiles = thumbnails(crop, meta, range(0, 360, STEP//2))
    args.out.mkdir(parents=True, exist_ok=False)
    write_extras(tiles, args.out)
    return dict(board_sha256=meta.get("board_sha256"), layer_sha256=meta["layer_sha256"])


def reopen(path):
    check(path.stat().st_size < 65536, "Use a small angles.json manifest")
    meta = json.loads(path.read_text(encoding="utf-8-sig"))
    check(isinstance(meta, dict) and meta.get("schema") == 1 and
          meta.get("directions") == {str(i+1): i*STEP for i in range(COUNT)},
          "Expected angles.json from this selector")
    layer = path.parent/"layer.png"
    board = path.parent/"angles.png"
    if "board_sha256" in meta:
        check(not board.is_symlink() and board.stat().st_size < 8 * 1024**2 and
              hashlib.sha256(board.read_bytes()).hexdigest() == meta["board_sha256"],
              "The visible chart has changed. Confirm which chart the player saw.")
    check(not layer.is_symlink() and layer.stat().st_size <= 64 * 1024**2 and
          hashlib.sha256(layer.read_bytes()).hexdigest() == meta["layer_sha256"],
          "Source changed. Rebuild the selection sheet.")
    crop = read_png(layer)
    check(meta.get("native_crop_size", list(crop.size)) == list(crop.size),
          "Native layer size changed. Rebuild the selection sheet.")
    for field in ("pivot", "crop_origin", "size"):
        pair = meta[field]
        check(isinstance(pair, list) and len(pair) == 2 and all(type(n) is int for n in pair),
              "Invalid item geometry")
    for p, start, extent, total in zip(meta["pivot"], meta["crop_origin"], crop.size, meta["size"]):
        check(0 <= p < total and 0 <= start < start+extent <= total, "Invalid layer bounds")
    return crop, meta


def resolve(args):
    if args.reply is not None:
        return wrap(reply_direction(args.reply) + args.nudge)
    return choose(args.number, args.between, args.degrees, args.nudge)


def make_nearby(args):
    """Show both half-step neighbours without replacing the previous choice."""
    crop, meta = reopen(args.sheet)
    target = resolve(args)
    directions = [wrap(target + delta) for delta in (-15, 0, 15)]
    tiles = thumbnails(crop, meta, directions)
    result = dict(zip(("left", "current", "right"), directions))
    result["distinct"] = len({tile.tobytes() for tile in tiles.values()})
    board = sheet_image(tiles, close_choices=True)
    args.out.mkdir(parents=True, exist_ok=False)
    board.save(args.out/"nearby.png")
    (args.out/"nearby.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    return result


def make_pick(args):
    path = args.sheet
    target = resolve(args)
    crop, meta = reopen(path)
    source_cw = wrap(meta["source_cw"])
    preview, pivot = rotate(crop, meta, target)
    local = signed(target - source_cw - wrap(args.parent_deg))
    result = dict(schema=1, part=meta["part"], label=label(target), target_cw=target,
                  source_cw=source_cw, parent_cw=args.parent_deg, local_cw=local,
                  native_scale=1, native_crop_size=list(crop.size), selected_size=list(preview.size),
                  original_pivot=meta["pivot"], preview_pivot=pivot,
                  layer_sha256=meta["layer_sha256"],
                  sheet_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    args.out.mkdir(parents=True, exist_ok=False)
    preview.save(args.out/"selected.png")
    (args.out/"selection.json").write_text(json.dumps(result, indent=2, ensure_ascii=False),
                                           encoding="utf8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    board = modes.add_parser("sheet", help="Create the 12-choice PNG and save its native source")
    board.add_argument("--full", action="store_true", help="Also export half-steps and offline HTML")
    inputs = board.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--rig", type=Path)
    inputs.add_argument("--image", type=Path)
    board.add_argument("--part", help="Rig part ID")
    board.add_argument("--pivot", type=int, nargs=2, metavar=("X", "Y"))
    angle = board.add_mutually_exclusive_group(required=True)
    angle.add_argument("--source-deg", type=float, help="Source direction clockwise from screen up")
    angle.add_argument("--axis", type=int, nargs=4, metavar=("X0", "Y0", "X1", "Y1"),
                       help="Two pixel coordinates pointing along the displayed direction")
    board.add_argument("--out", required=True, type=Path)
    extras = modes.add_parser("extras", help="Add half-steps and offline HTML for an existing sheet")
    extras.add_argument("sheet", type=Path, help="angles.json")
    extras.add_argument("--out", required=True, type=Path)
    pick = modes.add_parser("pick", help="Resolve a numbered or intermediate direction")
    nearby = modes.add_parser("nearby", help="Compare both neighbours of the current direction")
    for command in (pick, nearby):
        command.add_argument("sheet", type=Path, help="angles.json")
        selection = command.add_mutually_exclusive_group(required=True)
        selection.add_argument("--number", type=int)
        selection.add_argument("--between", type=int, nargs=2)
        selection.add_argument("--degrees", type=float)
        selection.add_argument("--reply", help="Short numeric reply or choice copied from the page")
        command.add_argument("--nudge", type=float, default=0, help="Additional clockwise degrees")
        command.add_argument("--out", required=True, type=Path)
    pick.add_argument("--parent-deg", type=float, default=0, help="Total parent rotation at this pose")
    args = parser.parse_args()
    try:
        result = {"sheet": make_sheet, "extras": make_extras,
                  "pick": make_pick, "nearby": make_nearby}[args.mode](args)
        print(json.dumps(result))
    except (KeyError, TypeError, ValueError, OverflowError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
