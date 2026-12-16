"""Measure native detail separately from preview colour loss. No aesthetic pass score."""
from math import sqrt
from PIL import Image, ImageChops


def edge_rms(sprite):
    """Adjacent-pixel contrast inside opaque art. Exclude the background and alpha edges."""
    rgb = sprite.convert("RGB")
    alpha = sprite.getchannel("A").point(lambda v: 255 if v == 255 else 0)
    w, h = sprite.size
    count = total = 0
    for dx, dy in ((1, 0), (0, 1)):
        if w <= dx or h <= dy:
            continue
        a, b = (0, 0, w-dx, h-dy), (dx, dy, w, h)
        mask = ImageChops.darker(alpha.crop(a), alpha.crop(b))
        r, g, blue = ImageChops.difference(rgb.crop(a), rgb.crop(b)).split()
        delta = ImageChops.lighter(ImageChops.lighter(r, g), blue)
        hist = delta.histogram(mask)
        total += sum(i*i*n for i,n in enumerate(hist))
        count += sum(hist)
    return sqrt(total/count) if count else None


def ratio(reference, sample):
    if not reference or sample is None:
        return None
    return round(sample/reference, 4)


def decoded(stream, tick, count):
    """Align identical frames coalesced by either encoder to the original clock."""
    seen = 0
    for i in range(stream.n_frames):
        stream.seek(i)
        frame = stream.convert("RGB")
        duration = stream.info.get("duration", 0)
        if duration <= 0 or duration % tick or seen + duration//tick > count:
            raise ValueError("Preview timing differs from the original PNG sequence")
        for _ in range(duration//tick):
            seen += 1
            yield frame
    if seen != count:
        raise ValueError("Missing preview frames")


def compare(out, stand, origin, tick, count, regions):
    """Read both exports and the written PNGs, using one fixed anchor throughout."""
    boxes = {"body": (0,0,*stand.size), **regions}
    reference = {k: edge_rms(stand.crop(box)) for k,box in boxes.items()}
    report = dict(native_vs_stand={}, gif_vs_native={}, webp_exact_frames=0,
                  low_contrast_frames={}, visual_review_required=True)
    x, y = origin
    window = (x,y,x+stand.width,y+stand.height)
    with Image.open(out/"idle.webp") as lossless, Image.open(out/"idle.gif") as gif:
        if lossless.size != gif.size:
            raise ValueError("Preview cameras differ")
        for i, (web, indexed) in enumerate(zip(decoded(lossless,tick,count),
                                                decoded(gif,tick,count), strict=True)):
            with Image.open(out/"frames"/f"{i:02}.png") as im:
                sprite = im.convert("RGBA")
            alpha = sprite.getchannel("A")
            diff = ImageChops.difference(web.crop(window), sprite.convert("RGB"))
            if any(ImageChops.multiply(c,alpha).getbbox() for c in diff.split()):
                raise ValueError(f"WebP changed native detail at frame {i+1}")
            report["webp_exact_frames"] += 1
            palette = indexed.crop(window)
            palette.putalpha(alpha)
            for name, box in boxes.items():
                native, preview = sprite.crop(box), palette.crop(box)
                val = edge_rms(native)
                detail = ratio(reference[name], val)
                encoded = ratio(val, edge_rms(preview))
                report["native_vs_stand"].setdefault(name, []).append(detail)
                report["gif_vs_native"].setdefault(name, []).append(encoded)
                for stage, score in (("png", detail), ("gif", encoded)):
                    if score is not None and score < .8:
                        report["low_contrast_frames"].setdefault(stage+"/"+name, []).append(i+1)
    if report["webp_exact_frames"] != count:
        raise ValueError("Check lossless preview length")
    return report
