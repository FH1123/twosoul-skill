"""The shared renderer must work independently of Idle and its 48-frame clock."""
import math
from pathlib import Path
import sys
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).parent / "skills/fh-pixel-motion/scripts"))
from motion_core import MotionRenderer, attach, follow_head, knee, rotation, offset


class RendererTest(unittest.TestCase):
    def test_follow_preserves_travel_and_intended_turn(self):
        for x, y, angle in [(0, 0, 0), (38, -16, 1.2), (-22, 17, 3.5)]:
            ref = x, y, angle, (1, 1)
            target = x+.25, y-.4, angle+.2, (.95, 1)
            adjusted = follow_head(target, ref, (.6, 1, .5))
            self.assertAlmostEqual(adjusted[0]-x, .15)
            self.assertEqual(adjusted[1], target[1])
            self.assertAlmostEqual(adjusted[2]-angle, .1)
            self.assertEqual(adjusted[3], target[3])
            self.assertIs(follow_head(target, ref, [1]*3), target)
        large = (30, 40, 0, (1, 1))
        limited = follow_head(large, (0, 0, 0, (1, 1)), [.5]*3)
        self.assertAlmostEqual(math.dist(limited[:2], large[:2]), .25)

    @staticmethod
    def renderer(**options):
        parts = {}
        for name, parent, bounds, color in (
                ("base", None, (4, 7, 10, 11), "navy"),
                ("fin", "base", (8, 7, 15, 11), "cyan")):
            im = Image.new("RGBA", (22, 20))
            im.paste(color, bounds)
            parts[name] = dict(image=im, pivot=(8, 8), parent=parent)
        opts = dict(root="base", mapped=set(parts), anchors=[], unit=1,
                    structure={"joints": {"fin": [3, 1]}})
        opts.update(options)
        return MotionRenderer(parts=parts, **opts)

    def test_world_pose_and_alpha_are_repeatable_without_legs_or_head(self):
        rig = self.renderer()
        def at(x):
            return rig.raster({n: (x, 8, 0, (1, 1)) for n in rig.parts})
        original = at(8)
        self.assertEqual(original.getbbox(), (4, 7, 15, 11))
        self.assertEqual(original.getpixel((8, 8)), (0, 255, 255, 255))
        self.assertEqual(at(10).getbbox(), (6, 7, 17, 11))
        self.assertEqual(at(8).tobytes(), original.tobytes())
        self.assertEqual(rig.pose_checks["occlusion"], [])

    def test_missing_overlap_fails(self):
        with self.assertRaisesRegex(ValueError, "joint coverage|joint overlap"):
            self.renderer().raster(dict(base=(8, 8, 0, (1, 1)), fin=(12, 8, 0, (1, 1))))

    def test_invalid_mapping_rejected_before_render(self):
        for opts in (dict(mapped={"fin"}), dict(face_box=[0, 0, 1, 1]),
                     dict(samples=5), dict(unit=0)):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                self.renderer(**opts)

    def test_geometry_matches_legacy_coordinates(self):
        self.assertEqual(knee((0, 0), (0, 8), 5, 5), (3, 4))
        theta = rotation((1, 0), (0, 1))
        self.assertAlmostEqual(theta, math.pi / 2)
        x, y = attach((1, 2, theta, (2, 1)), offset((2, 1), (1, 1)))
        self.assertAlmostEqual(x, 1)
        self.assertAlmostEqual(y, 4)
        with self.assertRaisesRegex(ValueError, "Leg cannot reach"):
            knee((0, 0), (0, 11), 5, 5)
