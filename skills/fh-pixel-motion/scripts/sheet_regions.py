"""Diagnose grid bleed and isolate explicitly assigned, separate sprite components."""
import argparse
import json
from pathlib import Path
import re

from PIL import Image, ImageDraw


def components(image, floor):
    """Label 8-connected horizontal runs. Memory follows the outlines, not all pixels."""
    if type(floor) is not int or not 1 <= floor <= 128:
        raise ValueError("An explicit alpha floor must be between 1 and 128")
    if image.mode != "RGBA":
        raise ValueError("Supply a transparent RGBA page")
    alpha = image.getchannel("A")
    if alpha.getextrema()[0] != 0:
        raise ValueError("A page needs transparent space between pieces")
    w, h = image.size
    line = re.compile(b"\x01+")
    pixels = alpha.point([0]*floor + [1]*(256-floor)).tobytes()
    labels, runs, prev = [], [], []

    def root(i):
        while i != labels[i]:
            labels[i] = labels[labels[i]]
            i = labels[i]
        return i

    for y in range(h):
        current = []
        start = 0
        for match in line.finditer(pixels, y*w, (y+1)*w):
            x, end = match.start()-y*w, match.end()-y*w
            while start < len(prev) and prev[start][1] < x:
                start += 1
            label = None
            i = start
            while i < len(prev) and prev[i][0] <= end:
                parent = root(prev[i][2])
                if label is None:
                    label = parent
                else:
                    labels[parent] = label
                i += 1
            if label is None:
                label = len(labels)
                labels.append(label)
            current.append((x, end, label))
            runs.append((x, y, end, label))
            if len(runs) > 500_000:
                raise ValueError("Too many fragmented runs. Regenerate a cleaner transparent sheet.")
        prev = current
    groups = {}
    for x, y, end, label in runs:
        groups.setdefault(root(label), []).append((x, y, end))
    return list(groups.values())


def explain(image, grid, floor=128):
    cols, rows = grid
    if cols < 1 or rows < 1 or cols*rows > 9:
        raise ValueError("Use 1 to 9 cells")
    w, h = image.size
    xs = [round(w*i/cols) for i in range(cols+1)]
    ys = [round(h*i/rows) for i in range(rows+1)]
    report = []
    for runs in components(image, floor):
        x, y, r = max(runs, key=lambda run: run[2]-run[0])
        box = (min(t[0] for t in runs), runs[0][1], max(t[2] for t in runs), runs[-1][1]+1)
        cells = set()
        for left, row_y, right in runs:
            row = next(j for j in range(rows) if row_y < ys[j+1])
            for col in range(cols):
                if left < xs[col+1] and right > xs[col]:
                    cells.add(row*cols+col+1)
        report.append(dict(box=box, seed=[(x+r-1)//2, y], cells=sorted(cells),
                           area=sum(e-l for l, _, e in runs)))
    return dict(size=image.size, alpha_floor=floor, components=len(report),
                crossing=sum(len(r["cells"])>1 for r in report),
                regions=sorted(report, key=lambda r: -r["area"])[:24])


def separate(image, cells, seeds, floor):
    """Select one whole component per named piece, without rectangular cross-contamination."""
    if not isinstance(seeds, list) or len(seeds) != len(cells):
        raise ValueError("Give one source seed per cell and null for each blank")
    groups = components(image, floor)
    if len(groups) != sum(name is not None for name in cells):
        raise ValueError("Component count differs from planned pieces. Check merged or stray art.")
    result = {}
    used = set()
    for i, (name, point) in enumerate(zip(cells, seeds)):
        if name is None and point is None:
            continue
        if (name is None or not isinstance(point, list) or len(point) != 2
                or not all(type(v) is int for v in point)):
            raise ValueError(f"Invalid region seed for cell {i+1}")
        px, py = point
        index = next((j for j, runs in enumerate(groups)
                      if any(y == py and x <= px < end for x,y,end in runs)), None)
        if index is None or index in used:
            raise ValueError(f"{name}: seed is transparent or selects a duplicate component")
        used.add(index)
        runs = groups[index]
        l, t = min(r[0] for r in runs), runs[0][1]
        r, b = max(row[2] for row in runs), runs[-1][1]+1
        if not (l > 0 and t > 0 and r < image.width and b < image.height):
            raise ValueError(f"{name}: component reaches the source page edge")
        mask = Image.new("L", (r-l, b-t))
        draw = ImageDraw.Draw(mask)
        for x, y, end in runs:
            draw.line((x-l, y-t, end-l-1, y-t), fill=255)
        art = Image.new("RGBA", mask.size)
        art.paste(image.crop((l,t,r,b)), (0,0), mask)
        result[i] = (art, [l,t,r,b])
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("page", type=Path)
    cli.add_argument("--grid", type=int, nargs=2, required=True, metavar=("COLS","ROWS"))
    cli.add_argument("--floor", type=int, default=128)
    args = cli.parse_args()
    try:
        with Image.open(args.page) as im:
            if im.format != "PNG" or im.n_frames != 1:
                raise ValueError("Use a single-frame PNG")
            print(json.dumps(explain(im.convert("RGBA"), args.grid, args.floor)))
    except (OSError, ValueError) as exc:
        cli.error(str(exc))
