"""Regression cases for a pop across the last-to-first frame boundary."""
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).parent / "skills/fh-pixel-motion/scripts"))
from idle import Idle, N, key_poses
from idle_demo import example
from motion_core import body_regions
from regions import head_cadence, mean_change


def measure(rig):
    frames, keys = rig.cycle()
    boxes = body_regions(rig, keys)
    head, shoulder = [[im.crop(boxes[k]).convert("RGBa") for im in frames]
                      for k in ("head_core", "shoulder")]
    changes = [mean_change(a, b) for a, b in zip(head, head[1:]+head[:1])]
    events = head_cadence(head, shoulder, [50]*N, True, 250)["review"]
    return max(changes), events


class FollowTest(unittest.TestCase):
    def test_repeatable_cross_seam_pop_reduced_without_extra_occlusion(self):
        with TemporaryDirectory() as tmp:
            for tall in (False, True):
                path = example(Path(tmp)/str(tall), tall)
                original = Idle(path)
                cfg = json.loads(path.read_text(encoding="utf8"))
                cfg["idle"]["head_follow"] = [.8, 1 if tall else .8, .8]
                path.write_text(json.dumps(cfg), encoding="utf8")
                fixed = Idle(path)
                if tall:
                    original.face_box = fixed.face_box = None
                before, events = measure(original)
                after, current = measure(fixed)
                self.assertTrue(any(e["first"] > e["last"] for e in events))
                self.assertEqual(current, [])
                self.assertGreater(after, 0)
                self.assertLess(after, before)
                self.assertEqual(fixed.occlusion_review, original.occlusion_review)
                for k in range(N):
                    a, b = original.solve(k), fixed.solve(k)
                    for name in fixed.mapped - {fixed.head}:
                        self.assertEqual(a[name], b[name])
                    self.assertLessEqual(math.dist(a[fixed.head][:2], b[fixed.head][:2]), .250001)
                    if tall:
                        self.assertEqual(a[fixed.head][1], b[fixed.head][1])

    def test_invalid_values_and_stale_review(self):
        with TemporaryDirectory() as tmp:
            path = example(Path(tmp)/"rig")
            poses = Path(tmp)/"poses"
            key_poses(Idle(path), poses)
            cfg = json.loads(path.read_text(encoding="utf8"))
            for bad in (None, 1, [1, 1], [1, False, 1], [0, 1, 1], [1, 1, 2]):
                cfg["idle"]["head_follow"] = bad
                path.write_text(json.dumps(cfg), encoding="utf8")
                with self.assertRaisesRegex(ValueError, "head_follow"):
                    Idle(path)
            cfg["idle"]["head_follow"] = [.8, .8, .8]
            path.write_text(json.dumps(cfg), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "Recheck changed pose"):
                key_poses(Idle(path), poses, verify=True)
