"""Inspect fixed sprite regions for holds and newly transparent pixels."""
import argparse
import json
from pathlib import Path
from statistics import median
from PIL import ImageChops, ImageDraw, ImageOps
from islands import native_frame
from timing import read_frames


def different(a, b, tolerance):
    # Premultiply to ignore invisible RGB. Never discard a change in alpha.
    diff = ImageChops.difference(a, b)
    bounds = diff.getextrema()
    return bounds[3][1] > 0 or any(hi > tolerance for _, hi in bounds[:3])


def enclosed(image, bg):
    # Flood from outside the crop. Open contours are not enclosed holes.
    mask = image.getchannel("a").point(lambda v: 255 if v else 0)
    if bg:
        for y in range(image.height):
            for x in range(image.width):
                if image.getpixel((x, y))[:3] in bg:
                    mask.putpixel((x, y), 0)
    if mask.getextrema()[0] == 255:
        return 0
    border = ImageOps.expand(mask, 1, fill=0)
    ImageDraw.floodfill(border, (0, 0), 255)
    return border.histogram()[0]


def changed_count(a, b, tolerance):
    r, g, blue, alpha = ImageChops.difference(a, b).split()
    rgb = ImageChops.lighter(ImageChops.lighter(r, g), blue)
    return ImageChops.lighter(rgb.point(lambda n: 255 if n > tolerance else 0),
                              alpha.point(lambda n: 255 if n else 0)).histogram()[255]


def mean_change(a, b):
    """Mean peak channel difference, including coverage on premultiplied frames."""
    r, g, blue, alpha = ImageChops.difference(a, b).split()
    peak = ImageChops.lighter(ImageChops.lighter(r, g), ImageChops.lighter(blue, alpha))
    return sum(i*n for i,n in enumerate(peak.histogram())) / (a.width*a.height)


def head_cadence(head, shoulder, delays, loop, hold_ms):
    """Flag near-still head patches that pop while the shoulders keep moving."""
    n = len(head)
    steps = range(n if loop else n-1)
    face = [mean_change(head[i], head[(i+1)%n]) for i in steps]
    body = [mean_change(shoulder[i], shoulder[(i+1)%n]) for i in steps]
    events = []
    for end, jump in enumerate(face):
        if jump < 12:
            continue
        first, moving, count = end, 0, 0
        while (first or loop) and count < n-1:
            prev = (first-1) % n
            if face[prev] > 2.5:
                break
            moving += body[prev] >= 3
            first = prev
            count += 1
        if count < 2 or moving*2 < count:
            continue
        ticks = [delays[(first+k)%n] for k in range(count+1)]
        ms = sum(ticks) if all(ticks) else None
        if ms is not None and ms < hold_ms:
            continue
        events.append(dict(first=first+1, last=end+1, exit_frame=(end+1)%n+1,
                           frames=count+1, ms=ms, shoulder_changes=moving,
                           exit_change=round(jump,2)))
    return dict(review=events, visual_review_required=True,
                note="Mean pixel change, not displacement. Check crop, blink and intended pauses.")


def measure(images, delays, tolerance, loop, hold_ms=250, bg=()):
    base = images[0].getchannel("a").point(lambda x: 255 if x else 0)
    gaps, runs = [], []
    start = 0
    for i, image in enumerate(images):
        lost = ImageChops.subtract(base, image.getchannel("a").point(lambda x: 255 if x else 0))
        count = lost.histogram()[255]
        if count:
            gaps.append({"frame": i+1, "pixels": count})
        if i and (different(images[start], image, tolerance) or
                  different(images[i-1], image, tolerance)):
            runs.append((start, i))
            start = i
    runs.append((start, len(images)))
    if loop and len(runs) > 1 and not different(images[-1], images[0], tolerance):
        last, end = runs[-1][0], runs[0][1]
        if all(not different(images[last], im, tolerance) for im in images[:end]):
            runs = runs[1:-1] + [(last, len(images) + end)]
    holds = []
    for start, stop in runs:
        ticks = (delays * 2)[start:stop]
        holds.append({"first": start+1, "last": (stop-1) % len(images)+1,
                      "frames": stop-start, "ms": sum(ticks) if None not in ticks else None})
    steps = [dict(first=i+1, last=(i+1) % len(images)+1,
                  pixels=changed_count(images[i], images[(i+1) % len(images)], tolerance))
             for i in range(len(images) if loop else len(images)-1)]
    spikes = []
    if all(ms and ms > 0 for ms in delays):
        rates = [step["pixels"]/ms for step, ms in zip(steps, delays)]
        moving = [r for r in rates if r]
        if len(moving) >= 3:
            baseline = median(moving)
            spikes = [dict(step, relative_rate=round(rate/baseline, 2))
                      for step, rate in zip(steps, rates) if rate >= 3*baseline]
    long_holds = []
    for hold in holds:
        if hold["ms"] is not None and hold["ms"] >= hold_ms:
            end = hold["last"]
            long_holds.append({**hold, "exit_pixels": steps[end-1]["pixels"] if end <= len(steps) else None})
    holes = [{"frame": i+1, "pixels": count} for i, im in enumerate(images)
             if (count := enclosed(im, bg))]
    return {"static": len(runs) == 1,
            "review_holds": long_holds, "review_spikes": spikes, "enclosed_clear": holes,
            "largest_step": max(steps, key=lambda step: step["pixels"]),
            "loop_step": steps[-1] if loop else None,
            "longest_hold": max(holds, key=lambda item: item["ms"] or item["frames"]),
            "newly_clear_vs_first": gaps}


def inspect(source, boxes, scale=1, tolerance=2, tick=None, loop=False, hold_ms=250, bg=()):
    if not boxes or not 0 <= tolerance <= 255 or (tick is not None and tick <= 0):
        raise ValueError("Supply regions, RGB tolerance 0..255 and positive frame times.")
    if hold_ms <= 0 or any(len(c) != 3 or any(not 0 <= v <= 255 for v in c) for c in bg):
        raise ValueError("Use a positive review interval and RGB background samples.")
    bg = {tuple(c) for c in bg}
    samples = {name: [] for name in boxes}
    transparent = False
    delays, size = [], None
    for _, delay, image in read_frames(source, tick):
        frame = native_frame(image, scale)
        if size is not None and frame.size != size:
            raise ValueError("Frame sizes differ. Align the canvas first.")
        size = frame.size
        transparent |= frame.getchannel("A").getextrema()[0] == 0
        delays.append(delay)
        for name, box in boxes.items():
            x, y, r, b = box
            if not (0 <= x < r <= size[0] and 0 <= y < b <= size[1]):
                raise ValueError(f"Invalid region: {name}")
            samples[name].append(frame.crop(box).convert("RGBa"))
    if len(delays) < 2:
        raise ValueError("Need at least two frames.")
    extra = {}
    if "head_core" in samples and "shoulder" in samples:
        extra["head_cadence"] = head_cadence(samples["head_core"], samples["shoulder"],
                                              delays, loop, hold_ms)
    return {**extra, "frames": len(delays), "size": list(size), "scale": scale,
            "total_ms": sum(delays) if None not in delays else None,
            "rgb_tolerance": tolerance, "loop": loop,
            "hold_ms": hold_ms, "background_samples": [list(c) for c in sorted(bg)],
            "has_transparency": transparent, "known_timing": all(t is not None and t > 0 for t in delays),
            "regions": {name: {"box": list(boxes[name]), **measure(images, delays, tolerance, loop, hold_ms, bg)}
                        for name, images in samples.items()},
            "note": "Review candidates only. Frames start at 1. Steps count changed pixels, not travel. "
                    "Opaque scenes need separate alpha checks. Holds and holes may be intentional."}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("--box", action="append", nargs=5, required=True,
                     metavar=("NAME", "LEFT", "TOP", "RIGHT", "BOTTOM"))
    cli.add_argument("--scale", type=int, default=1)
    cli.add_argument("--tolerance", type=int, default=2)
    cli.add_argument("--tick-ms", type=int)
    cli.add_argument("--loop", action="store_true")
    cli.add_argument("--hold-ms", type=int, default=250)
    cli.add_argument("--bg", action="append", nargs=3, type=int, default=[], metavar=("R", "G", "B"))
    args = cli.parse_args()
    try:
        boxes = {name: tuple(map(int, coords)) for name, *coords in args.box}
        if len(boxes) != len(args.box):
            raise ValueError("Duplicate region names.")
        print(json.dumps(inspect(args.source, boxes, args.scale, args.tolerance,
                                 args.tick_ms, args.loop, args.hold_ms, args.bg), indent=2))
    except (OSError, ValueError, EOFError, Image.DecompressionBombError) as exc:
        cli.error(str(exc))
