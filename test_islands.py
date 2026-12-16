import sys
from pathlib import Path
import tempfile
import unittest
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent / "skills" / "fh-pixel-motion" / "scripts"))
from islands import inspect, inspect_frame


class IslandsTest(unittest.TestCase):
    def setUp(self):
        self.layer = Image.new("RGBA", (32, 24))
        self.layer.paste((50, 22, 90, 255), (12, 6, 25, 18))
        self.layer.paste((40, 20, 80, 255), (3, 6, 11, 8))

    def test_break_and_diagonal_contact(self):
        self.assertEqual(inspect_frame(self.layer), [{"area": 16, "box": [3, 6, 11, 8]}])
        self.layer.putpixel((11, 5), (33, 40, 20, 255))
        self.assertEqual(inspect_frame(self.layer), [])

    def test_flat_scaled_preview(self):
        bg = (173, 188, 194)
        image = Image.new("RGBA", self.layer.size, bg + (255,))
        image.alpha_composite(self.layer)
        big = image.resize((128, 96), Image.Resampling.NEAREST)
        with self.assertRaises(ValueError):
            inspect_frame(big)
        self.assertEqual(inspect_frame(big, bg, 4), inspect_frame(self.layer))
        big.putpixel((3, 3), (1, 2, 3, 255))
        with self.assertRaises(ValueError):
            inspect_frame(big, bg, 4)

    def test_numbered_sequence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.layer.save(root / "12.png")
            self.layer.paste((1, 2, 3, 255), (11, 6, 12, 8))
            self.layer.save(root / "2.png")
            result = inspect(root, min_area=16)
            self.assertEqual([hit["frame_1based"] for hit in result["review"]], [2])
            self.assertEqual(result["review"][0]["source"], "12.png")
            self.assertFalse(inspect(root, min_area=17)["review"])


if __name__ == "__main__":
    unittest.main()
