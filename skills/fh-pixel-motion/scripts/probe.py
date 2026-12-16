"""Read image metadata and alpha bounds. No segmentation or asset writes."""
import argparse
import hashlib
import json
from pathlib import Path
import warnings

from PIL import Image


def probe(path):
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(path) as src:
            width, height = src.size
            count = getattr(src, "n_frames", 1)
            orientation = src.getexif().get(274, 1)
            result = {
                "format": src.format,
                "canvas_stored_px": [width, height],
                "exif_orientation": orientation,
                "container_frames": count,
                "alpha_bounds_xyxy_exclusive": None,
                "note": "Canvas only. A single frame may still be an atlas.",
            }
            if count != 1:
                result["note"] = "Multiple frames or pages. Review timing and layout separately."
            elif orientation != 1:
                result["note"] = "Oriented source. Check displayed orientation before measuring."
            elif width * height > 16_777_216:
                result["note"] = "Metadata only. Large canvas, skipped alpha scan."
            else:
                alpha = src.convert("RGBA").getchannel("A")
                low, high = alpha.getextrema()
                if high == 0:
                    result["note"] = "Empty transparent canvas. No visible pixels."
                elif low == 255:
                    result["note"] = "Opaque canvas. Character bounds unknown."
                else:
                    result["alpha_bounds_xyxy_exclusive"] = alpha.getbbox()
                    result["note"] = "All visible pixels, including effects, other subjects and shadows."
    with path.open("rb") as f:
        digest = hashlib.sha256()
        for block in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(block)
    result["sha256"] = digest.hexdigest()
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(probe(args.image), indent=2))
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError,
            Image.DecompressionBombWarning) as exc:
        parser.error(str(exc))
