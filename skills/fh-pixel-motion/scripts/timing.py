"""Read GIF/WebP delays or PNG frames. Measure visual changes, not runtime performance."""
import argparse
import json
from pathlib import Path
import re

from PIL import Image, ImageChops


def read_frames(source, tick):
    if source.is_dir():
        def key(p):
            return [int(s) if s.isdigit() else s.casefold()
                    for s in re.split(r"(\d+)", p.name)]

        paths = sorted((p for p in source.iterdir() if p.suffix.lower() == ".png"), key=key)
        for path in paths:
            with Image.open(path) as image:
                if image.format != "PNG" or getattr(image, "n_frames", 1) != 1:
                    raise ValueError(f"Expected a single PNG in {path.name}")
                yield path.name, tick, image.convert("RGBA")
    else:
        if tick is not None:
            raise ValueError("--tick-ms is for PNG sequences only.")
        with Image.open(source) as image:
            if image.format not in ("GIF", "WEBP"):
                raise ValueError("Supply a GIF, animated WebP or directory of PNG frames.")
            for i in range(image.n_frames):
                image.seek(i)
                image.load()  # WebP sets the frame duration on decode.
                yield str(i), image.info.get("duration"), image.convert("RGBA")


def changes(a, b):
    if a.size != b.size:
        raise ValueError("Frame sizes differ. Check canvas alignment before comparing.")
    # Ignore RGB data hidden under fully transparent pixels.
    r, g, blue, alpha = ImageChops.difference(a, b).split()
    rgb = ImageChops.lighter(ImageChops.lighter(r, g), blue)
    visible = ImageChops.lighter(a.getchannel("A"), b.getchannel("A")).point(
        lambda value: 255 if value else 0)
    diff = ImageChops.lighter(ImageChops.darker(rgb, visible), alpha)
    return a.width * a.height - diff.histogram()[0]


def inspect(source, tick=None, loop=False):
    if tick is not None and tick <= 0:
        raise ValueError("Frame interval must be positive.")
    rows = []
    previous = first = None
    for name, duration, frame in read_frames(source, tick):
        if first is None:
            first = frame
        else:
            rows[-1]["changed_pixels_to_next"] = changes(previous, frame)
        rows.append({"frame": name, "ms": duration, "changed_pixels_to_next": None})
        previous = frame
    if len(rows) < 2:
        raise ValueError("Need at least two frames. A sprite sheet needs slicing first.")
    if loop:
        rows[-1]["changed_pixels_to_next"] = changes(previous, first)
    total = sum(row["ms"] for row in rows) if all(row["ms"] is not None for row in rows) else None
    return {
        "time_source": ("WEBP" if source.suffix.lower() == ".webp" else "GIF")
                       if source.is_file() else ("provided" if tick else "unknown"),
        "reported_total_ms": total,
        "include_last_to_first": loop,
        "identical_next": [row["frame"] for row in rows if row["changed_pixels_to_next"] == 0],
        "frames": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--tick-ms", type=int)
    parser.add_argument("--loop", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(inspect(args.source, args.tick_ms, args.loop), indent=2))
    except (OSError, ValueError, EOFError, Image.DecompressionBombError) as exc:
        parser.error(str(exc))
