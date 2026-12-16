"""Clock, palette and review contracts for the three game-scale idle variants."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).parent / "skills/fh-pixel-motion/scripts"))
from idle import Idle, export, key_poses
from idle_demo import example
from motion_core import continuous_layer, style_clock


class ContinuousLayerTest(unittest.TestCase):
    def test_mesh_and_affine_agree_at_rest(self):
        tile = Image.new("RGBA", (4, 3), (160, 100, 40, 255))
        tile.putpixel((2, 1), (220, 180, 160, 255))
        a = continuous_layer(tile, (8, 6), (1,0,-2,0,1,-1))
        b = continuous_layer(tile, (8, 6), [((2,1,6,4),(0,0,0,3,4,3,4,0))], mesh=True)
        self.assertEqual(a.tobytes(), b.tobytes())
        self.assertEqual(a.crop((2,1,6,4)).tobytes(),tile.tobytes())

    def test_fractional_coverage_ignores_transparent_rgb(self):
        tile = Image.new("RGBA", (3, 2), (255, 0, 255, 0))
        tile.putpixel((1, 1), (0, 200, 0, 255))
        for i in range(1,8):
            layer = continuous_layer(tile, (4, 2), (1,0,-i/8,0,1,0))
            red,green,blue,a = layer.getpixel((2,1))
            self.assertLessEqual(abs(a-i*255/8),1)
            self.assertEqual((red,blue), (0,0))
            self.assertGreater(green,150)


class IdleStylesTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = example(self.root / "short")

    def test_style_clock(self):
        for mode, expected in (("legacy", (48, 50)), ("fluid", (48, 50)), ("crisp", (24, 100))):
            self.assertEqual(style_clock(mode, 48, 50), expected)
        for args in (("crisp", 47, 50), ("crisp", 48, 0), ("crisp", 48, 70), ("unknown", 48, 50)):
            with self.assertRaises(ValueError):
                style_clock(*args)

    def test_classic_no_new_colours_and_integer_pivots(self):
        for path in [self.path, example(self.root / "tall", True)]:
            rig = Idle(path, style_mode="crisp")
            palette = set()
            for part in rig.parts.values():
                tile = part["image"]
                palette.update(c for n, c in tile.getcolors(tile.width*tile.height) if c[3])
            frames, keys = rig.cycle()
            self.assertEqual(len(frames), 24)
            self.assertEqual(rig.solve(0), rig.solve(24))
            self.assertGreater(len({tuple(row[rig.head]) for row in keys}), 1)
            for frame, pose in zip(frames, keys, strict=True):
                self.assertTrue(all(type(v) is int for xy in pose.values() for v in xy))
                colors = {c for n, c in frame.getcolors(frame.width*frame.height) if c[3]}
                self.assertFalse(colors - palette)

    def test_classic_atlas_and_review(self):
        poses = self.root / "keys"
        key_poses(Idle(self.path, style_mode="crisp"), poses)
        with self.assertRaisesRegex(ValueError, "Recheck|No such file"):
            export(self.path, self.root/"other", reviewed=poses, style_mode="fluid")
        dest = self.root/"classic"
        export(self.path, dest, reviewed=poses, style_mode="crisp")
        data = json.loads((dest/"idle.json").read_text(encoding="utf8"))
        self.assertEqual((data["frames"], data["tick_ms"], data["total_ms"]), (24, 100, 2400))
        self.assertEqual(data["sampling"], "nearest")
        w, h = data["size"]
        with Image.open(dest/"idle.png") as im:
            self.assertEqual(im.size, (8*w, 3*h))

    def test_fluid_reproduces_b_without_changing_default(self):
        rig = Idle(self.path, style_mode="fluid")
        self.assertEqual(rig.head_follow, [.8, 1, .8])
        self.assertTrue(rig.face_box)
        self.assertEqual(Idle(self.path).head_follow, [1, 1, 1])
        cfg = json.loads(self.path.read_text(encoding="utf8"))
        cfg["idle"]["head_follow"] = [.8, 1, .8]
        self.path.write_text(json.dumps(cfg), encoding="utf8")
        old = Idle(self.path)
        for k in range(rig.count):
            self.assertEqual(rig.solve(k), old.solve(k))
