"""Regression cases for timing evidence. No aesthetic verdicts."""
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

ROOT = Path(__file__).resolve().parent
SAMPLE = ROOT / "examples" / "courier"
sys.path.insert(0, str(ROOT / "skills" / "fh-pixel-motion" / "scripts"))
from timing import inspect


class Timings(unittest.TestCase):
    def test_sample(self):
        gif = inspect(SAMPLE / "run.gif", loop=True)
        self.assertEqual(gif["reported_total_ms"], 640)
        self.assertEqual(len(gif["frames"]), 16)
        seq = inspect(SAMPLE / "frames", 40, True)
        self.assertEqual(seq["reported_total_ms"], 640)
        self.assertFalse(seq["identical_next"])
        self.assertTrue(seq["frames"][-1]["changed_pixels_to_next"])
        self.assertIsNone(inspect(SAMPLE / "frames")["reported_total_ms"])
        with self.assertRaises(ValueError):
            inspect(SAMPLE / "run.gif", 55)
        with self.assertRaises(ValueError):
            inspect(SAMPLE / "run.png")

    def test_timing_and_order(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = Image.new("RGBA", (5, 4), (1, 2, 3, 0))
            b = Image.new("RGBA", (5, 4), (2, 1, 1, 0))
            c = b.copy()
            c.putpixel((0, 1), (3, 2, 1, 255))
            for number, im in [(10, c), (2, b), (1, a), (11, a)]:
                im.save(root / f"frame{number}.png")
            report = inspect(root, 60, loop=True)
            self.assertEqual(report["identical_next"], ["frame1.png", "frame11.png"])
            self.assertEqual([r["changed_pixels_to_next"] for r in report["frames"]], [0, 1, 1, 0])
            self.assertEqual(inspect(root)["identical_next"], ["frame1.png"])
            Image.new("RGB", (6, 4)).save(root / "x.png")
            with self.assertRaises(ValueError):
                inspect(root)

    def test_unequal_delays(self):
        with TemporaryDirectory() as tmp:
            gif = Path(tmp) / "timing.gif"
            frames = [Image.new("RGB", (3, 3), color) for color in ("red", "blue", "white")]
            frames[0].save(gif, save_all=True, append_images=frames[1:], duration=[40, 120, 50])
            self.assertEqual([r["ms"] for r in inspect(gif)["frames"]], [40, 120, 50])


if __name__ == "__main__":
    unittest.main()
