"""Locate detached pixels on transparent sprites or flat-background previews."""
import argparse
import json
from pathlib import Path
from PIL import Image
from timing import read_frames


def native_frame(frame, scale):
    if scale < 1 or frame.width % scale or frame.height % scale:
        raise ValueError("Scale must divide both dimensions.")
    if scale > 1:
        size = frame.width // scale, frame.height // scale
        native = frame.resize(size, Image.Resampling.NEAREST)
        if native.resize(frame.size, Image.Resampling.NEAREST).tobytes() != frame.tobytes():
            raise ValueError("This is not exact integer nearest-neighbour enlargement.")
        return native
    return frame


def inspect_frame(frame, background=None, scale=1):
    frame = native_frame(frame, scale)
    if background is None and frame.getchannel("A").getextrema()[0] != 0:
        raise ValueError("Use a transparent sequence or specify --bg R G B for flat colour.")
    w = frame.width
    pixels = frame.load()
    visible = {(x, y) for y in range(frame.height) for x in range(w)
               if pixels[x, y][3] and pixels[x, y][:3] != background}
    if not visible:
        raise ValueError("No foreground pixels.")
    blobs = []
    while visible:
        x, y = visible.pop()
        stack = [(x, y)]
        l = r = x
        t = b = y
        area = 0
        while stack:
            x, y = stack.pop()
            l, r = min(l, x), max(r, x)
            t, b = min(t, y), max(b, y)
            area += 1
            for u in range(x-1, x+2):
                for v in range(y-1, y+2):
                    if (u, v) in visible:
                        visible.remove((u, v))
                        stack.append((u, v))
        blobs.append({"area": area, "box": [l, t, r+1, b+1]})
    return sorted(blobs, key=lambda item: (-item["area"], item["box"]))[1:]


def inspect(source, background=None, scale=1, min_area=1):
    if min_area < 1:
        raise ValueError("Minimum area must be positive.")
    if background is not None:
        background = tuple(background)
        if len(background) != 3 or not all(0 <= x <= 255 for x in background):
            raise ValueError("Use three RGB values from 0 to 255.")
    hits, count = [], 0
    for name, _, frame in read_frames(source, None):
        count += 1
        blobs = inspect_frame(frame, background, scale)
        candidates = [item for item in blobs if item["area"] >= min_area]
        if candidates:
            hits.append({"frame_1based": count, "source": name, "regions": candidates})
    if not count:
        raise ValueError("No PNG frames found.")
    return {"frames": count, "scale": scale, "min_area": min_area,
            "review": hits, "note": "Check visually. Largest component excluded. "
            "Boxes use exclusive right and bottom edges in native pixels."}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("--bg", type=int, nargs=3, help="Flat RGB background")
    cli.add_argument("--scale", type=int, default=1)
    cli.add_argument("--min-area", type=int, default=1)
    args = cli.parse_args()
    try:
        print(json.dumps(inspect(args.source, args.bg, args.scale, args.min_area), indent=2))
    except (OSError, ValueError, EOFError, Image.DecompressionBombError) as exc:
        cli.error(str(exc))
