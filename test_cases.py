"""Validate the actual contrasts in the small, offline performance casebook."""
from pathlib import Path
import sys
import unittest

from PIL import Image, ImageChops

PACKAGE = Path(__file__).resolve().parent
SKILL = PACKAGE / "skills" / "fh-pixel-motion"
CASES = SKILL / "assets" / "cases"
sys.path.insert(0, str(SKILL / "scripts"))
import regions
import timing


class Casebook(unittest.TestCase):
    def test_cadence_only(self):
        steady = CASES / "breath.gif"
        hitch = CASES / "hitch.gif"
        delays = []
        frames = zip(timing.read_frames(steady, None), timing.read_frames(hitch, None), strict=True)
        for (i, ms, first), (j, other_ms, second) in frames:
            self.assertEqual((i, first.size, ms), (j, second.size, 50))
            self.assertEqual(first.tobytes(), second.tobytes())
            delays.append(other_ms)
        self.assertEqual(delays, [50] * 19 + [410] + [20] * 12 + [50] * 16)
        self.assertEqual(sum(delays), 2400)
        for path, longest in ((steady, 50), (hitch, 410)):
            boxes = {"shoulders": (340, 130, 401, 202), "legs": (351, 197, 400, 227)}
            results = regions.inspect(path, boxes, loop=True)["regions"]
            for result in results.values():
                self.assertEqual(result["longest_hold"]["ms"], longest)
                if path == hitch:
                    self.assertEqual(result["longest_hold"]["first"], 20)

    def test_wind_is_not_a_new_stride(self):
        example = PACKAGE / "examples" / "courier"
        with Image.open(CASES / "wind.gif") as im:
            self.assertEqual(im.n_frames, 16)
            for i in range(im.n_frames):
                im.seek(i)
                frame = im.convert("RGB")
                # Compare only opaque actor pixels. The two backgrounds differ.
                with Image.open(example / "frames" / f"{i:02}.png") as sprite:
                    alpha = sprite.getchannel("A")
                left, right = (frame.crop((x, 141, x + 112, 229)) for x in (60, 300))
                delta = ImageChops.difference(left, right)
                diff = Image.composite(delta, Image.new("RGB", delta.size), alpha)
                self.assertIsNotNone(diff.getbbox())
                self.assertLessEqual(diff.getbbox()[2], 56)
                self.assertLess(diff.getbbox()[3], 60)


if __name__ == "__main__":
    unittest.main()
