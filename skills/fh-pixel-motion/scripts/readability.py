"""Check native sprite boundaries in a fixed camera. Colour checks are review hints only."""
import argparse
import json
from pathlib import Path

from PIL import Image, ImageChops

from preview import layout, read_frames
from detail import edge_rms, ratio

LOW_DELTA = 24


def camera_options(cli):
    cli.add_argument("--background", type=Path, help="Empty project scene at native screen resolution")
    cli.add_argument("--ground-y", type=int, help="Row immediately below the soles in that scene")
    cli.add_argument("--center-x", type=int, help="Screen X of the character anchor")


def camera(frames, pivot, background, ground_y, center_x):
    if background is None:
        if center_x is not None:
            raise ValueError("Specify --center-x only with a project background")
        bg, origins = layout([frames], pivot, None, ground_y)
        return bg, origins[0]
    with Image.open(background) as src:
        if (src.width <= src.height or src.is_animated or
                src.convert("RGBA").getchannel("A").getextrema() != (255,255)):
            raise ValueError("Use a single opaque landscape background")
        bg = src.convert("RGB")
    if center_x is None:
        center_x = bg.width//2
    if type(ground_y) is not int or not 0 < ground_y < bg.height or not 0 < center_x < bg.width:
        raise ValueError("Set --ground-y and an on-screen anchor for the project camera")
    return bg, (center_x-pivot[0], ground_y-pivot[1])


def boundaries(frame, scene, origin, layers=None, parents=None, focus=None):
    """Count weak shared borders after occlusion, distinguishing outer and inner edges."""
    if layers is None:
        layers = {"sprite": frame.getchannel("A")}
    owners = Image.new("I", frame.size)
    names = [None]
    for name, alpha in layers.items():
        if alpha.size != frame.size or alpha.mode != "L":
            raise ValueError(f"Expected aligned alpha mask for {name}")
        owners.paste(len(names), (0,0,*frame.size), alpha.point([0]*128+[255]*128))
        names.append(name)
    if not owners.getbbox():
        return {"edges": [], "review": ["No opaque contour to measure"], "hidden": []}
    ox, oy = origin
    left, top, right, bottom = owners.getbbox()
    # A one-pixel border includes both sides even for a tightly cropped PNG.
    patch = owners.crop((left-1, top-1, right+1, bottom+1))
    color = scene.load()
    ids = patch.load()
    edges = {}
    visible = set()
    for y in range(patch.height-1):
        for x in range(patch.width-1):
            a = ids[x,y]
            visible.add(a)
            for dx, dy in ((1,0),(0,1)):
                b = ids[x+dx,y+dy]
                if a == b:
                    continue
                pair = (a,b) if a < b else (b,a)
                counts = edges.setdefault(pair, [0,0])
                counts[0] += 1
                sx, sy = x + left-1 + ox, y + top-1 + oy
                before, after = color[sx,sy], color[sx+dx,sy+dy]
                if max(abs(c-d) for c,d in zip(before, after)) < LOW_DELTA:
                    counts[1] += 1
    hidden = [name for i,name in enumerate(names) if i and i not in visible]
    review = [f"{name}: hidden or below alpha 128" for name in hidden]
    records = []
    for (a,b), (total,weak) in sorted(edges.items()):
        pair = [names[a], names[b]]
        records.append(dict(between=pair, samples=total, weak=weak))
        # A continuous sleeve need not show a seam at the elbow. Always check the outline.
        if a:
            if focus is not None:
                if pair not in focus and pair[::-1] not in focus:
                    continue
            elif parents and (parents.get(names[a]) == names[b] or parents.get(names[b]) == names[a]):
                continue
        if total >= 4 and weak*2 >= total:
            review.append(f"{names[a] or 'scene'} / {names[b]}: weak boundary {weak}/{total}")
    return dict(edges=records, review=review, hidden=hidden)


def inspect(frames, pivot, out, *, masks=None, background=None, ground_y=None, center_x=None,
            parents=None, focus=None, save_poses=False, stand=None):
    """Write a 1x scene, a separate 2x internal inspection image and per-frame evidence."""
    first = next(iter(frames.values()))
    if stand is not None:
        if (stand.mode != "RGBA" or stand.size != first.size or
                stand.getchannel("A").getextrema() != (0,255)):
            raise ValueError("Use a transparent approved stand on the same native canvas")
        baseline = edge_rms(stand)
    if focus is not None:
        if (not isinstance(focus, list) or not focus or not masks or
                any(not isinstance(pair, list) or len(pair) != 2 or pair[0] == pair[1]
                    or not all(k in next(iter(masks.values())) for k in pair) for pair in focus)):
            raise ValueError("structure.distinguish must name pairs of different layers")
    if not (0 <= pivot[0] <= first.width and 0 <= pivot[1] <= first.height):
        raise ValueError("Keep the anchor inside the sprite canvas")
    for name, frame in frames.items():
        if frame.mode != "RGBA" or frame.size != first.size or not frame.getbbox():
            raise ValueError(f"{name}: use nonempty aligned RGBA frames")
    bg, origin = camera(list(frames.values()), pivot, background, ground_y, center_x)
    ox, oy = origin
    report = dict(camera="project" if background else "example", viewport=list(bg.size),
                  native_canvas=list(first.size), origin=list(origin), pivot=list(pivot),
                  scale=1, edge_delta=LOW_DELTA, visual_review_required=True, frames={})
    for index, (name, frame) in enumerate(frames.items()):
        l,t,r,b = frame.getbbox()
        box = [l+ox, t+oy, r+ox, b+oy]
        if min(box[:2]) <= 0 or box[2] >= bg.width or box[3] >= bg.height:
            raise ValueError(f"{name}: clipped by camera. Check placement and space without resizing.")
        scene = bg.copy()
        scene.paste(frame, origin, frame)
        changes = ImageChops.difference(scene.crop(box), bg.crop(box))
        if not changes.getbbox():
            raise ValueError(f"{name}: sprite indistinguishable from background")
        result = boundaries(frame, scene, origin, masks[name] if masks else None, parents, focus)
        result.update(screen_box=box, height_fraction=round((b-t)/bg.height, 4))
        if stand is not None:
            score = ratio(baseline, edge_rms(frame))
            result["native_vs_stand"] = score
            if score is None or score < .8:
                result["review"].append("Compare detail with the approved sprite at native size")
        report["frames"][name] = result
        if not index:
            scene.save(out/"scene.png")
            first.resize((first.width*2, first.height*2), Image.Resampling.NEAREST).save(out/"inspect-2x.png")
        if save_poses:
            scene.save(out/f"pose-{index+1:02d}-scene.png")
        elif name in ("fold", "reach"):
            scene.save(out/(name+"-scene.png"))
    (out/"readability.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    return report


def summary(report):
    flagged = [k for k,v in report["frames"].items() if v["review"]]
    return {"camera": report["camera"], "frames_checked": len(report["frames"]),
            "review_frames": flagged, "visual_review_required": True}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path, help="Transparent native PNG or numbered PNG directory")
    cli.add_argument("--pivot", type=int, nargs=2, required=True, metavar=("X","Y"))
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--poses", action="store_true", help="Save a scene for each full-body key pose before inbetweens")
    cli.add_argument("--stand", type=Path, help="Approved native transparent standing PNG for contrast review")
    camera_options(cli)
    args = cli.parse_args()
    try:
        if args.source.is_dir():
            frames = {str(i): f for i, f in enumerate(read_frames(args.source), 1)}
        else:
            with Image.open(args.source) as im:
                if im.format != "PNG" or im.n_frames != 1 or im.convert("RGBA").getchannel("A").getextrema()[0]:
                    raise ValueError("Use a transparent native sprite, not a scene screenshot")
                frames = {"rest": im.convert("RGBA")}
        stand = None
        if args.stand:
            with Image.open(args.stand) as im:
                if im.format != "PNG" or im.n_frames != 1:
                    raise ValueError("Use a single standing PNG")
                stand = im.convert("RGBA")
        args.out.mkdir(parents=True, exist_ok=False)
        result = inspect(frames, args.pivot, args.out, background=args.background,
                         ground_y=args.ground_y, center_x=args.center_x,
                         save_poses=args.poses, stand=stand)
        print(json.dumps(summary(result)))
    except (OSError, ValueError) as error:
        cli.error(str(error))
