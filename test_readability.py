"""Verify 1x/2x separation, fixed game framing and visible, not hidden, boundaries."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from PIL import Image

SCRIPTS = Path(__file__).resolve().parent/"skills/fh-pixel-motion/scripts"
sys.path.insert(0, str(SCRIPTS))
from readability import inspect, summary


class ReadabilityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root/"review"
        self.out.mkdir()
        self.bg = self.root/"evening.png"
        Image.new("RGB", (240, 135), "#44386a").save(self.bg)
        self.sprite = Image.new("RGBA", (56,64))
        self.sprite.paste("#473b6e", (18,8,38,60))
        self.camera = dict(background=self.bg, ground_y=110, center_x=80)
        self.pivot = (28,60)

    def test_fixed_game_view_and_integer_detail_preserve_native_art(self):
        data = self.sprite.tobytes()
        raised = Image.new("RGBA", self.sprite.size)
        raised.paste(self.sprite, (2,-6))
        report = inspect({"rest": self.sprite, "reach": raised}, self.pivot, self.out, **self.camera)
        self.assertEqual(report["origin"], [52,50])
        self.assertEqual(report["scale"], 1)
        self.assertEqual(report["frames"]["rest"]["screen_box"], [70,58,90,110])
        self.assertEqual(report["frames"]["reach"]["screen_box"], [72,52,92,104])
        self.assertEqual(report["camera"], "project")
        with Image.open(self.out/"scene.png") as scene:
            self.assertEqual(scene.size, (240,135))
            expected = Image.new("RGB", scene.size, "#44386a")
            expected.paste(self.sprite, (52,50), self.sprite)
            self.assertEqual(scene.tobytes(), expected.tobytes())
        with Image.open(self.out/"inspect-2x.png") as zoom:
            self.assertEqual(zoom.size, (112,128))
            self.assertEqual(zoom.tobytes(), self.sprite.resize(zoom.size, Image.Resampling.NEAREST).tobytes())
        self.assertEqual(data, self.sprite.tobytes())
        self.assertEqual(json.loads((self.out/"readability.json").read_text()), report)

    def test_near_colour_warns_but_clear_same_hue_keeps_manual_review(self):
        self.assertEqual(summary(inspect({"rest":self.sprite}, self.pivot, self.out,
                                         **self.camera))["review_frames"], ["rest"])
        self.sprite.paste("#ae90f2", (18,8,38,60))
        report = inspect({"rest":self.sprite}, self.pivot, self.out, **self.camera)
        self.assertEqual(summary(report)["review_frames"], [])
        self.assertTrue(summary(report)["visual_review_required"])
        self.assertEqual(report["frames"]["rest"]["edges"],
                         [dict(between=[None,"sprite"], samples=144, weak=0)])

    def test_detail_compares_opaque_neighbours_not_background_or_translation(self):
        from PIL import ImageFilter
        sprite = self.sprite.copy()
        for x in range(18,38,2):
            sprite.paste("white", (x,8,x+1,60))
        moved = Image.new("RGBA", sprite.size)
        moved.paste(sprite, (4,-3))
        blurred = moved.filter(ImageFilter.GaussianBlur(1))
        check = inspect({"moved":moved,"blur":blurred}, self.pivot, self.out, stand=sprite, **self.camera)
        self.assertEqual(check["frames"]["moved"]["native_vs_stand"],1)
        self.assertLess(check["frames"]["blur"]["native_vs_stand"],.8)
        self.assertIn("blur",summary(check)["review_frames"])
        with self.assertRaisesRegex(ValueError,"transparent approved"):
            inspect({"a":moved},self.pivot,self.out,stand=sprite.convert("RGB"))

    def test_hidden_and_low_contrast_inner_parts_are_distinct(self):
        self.sprite.paste("#e2b5f1", (18,8,38,60))
        self.sprite.paste("#dcb6f6", (23,20,31,42))
        elbow = Image.new("L", self.sprite.size)
        elbow.paste(255, (23,20,31,42))
        masks = {"rest": {"hidden": elbow, "waist": self.sprite.getchannel("A"), "arm": elbow}}
        report = inspect({"rest":self.sprite}, self.pivot, self.out, masks=masks, **self.camera)
        entry = report["frames"]["rest"]
        self.assertEqual(entry["hidden"], ["hidden"])
        self.assertTrue(any("waist / arm" in hint for hint in entry["review"]))
        self.assertFalse(any("scene /" in hint for hint in entry["review"]))
        self.assertFalse(any("hidden" in item["between"] for item in entry["edges"]))

    def test_invisible_sprite_and_clipped_extreme_block_review(self):
        self.sprite.paste("#44386a", (18,8,38,60))
        with self.assertRaisesRegex(ValueError, "indistinguishable"):
            inspect({"rest":self.sprite}, self.pivot, self.out, **self.camera)
        self.sprite.paste("#ffffff", (18,8,38,60))
        with self.assertRaisesRegex(ValueError, "clipped"):
            inspect({"rest":self.sprite}, self.pivot, self.out,
                    **dict(self.camera, center_x=5))
        with self.assertRaisesRegex(ValueError, "ground-y"):
            inspect({"rest":self.sprite}, self.pivot, self.out, background=self.bg)

    def test_continuous_sleeve_is_quiet_but_a_selected_pair_is_reviewed(self):
        self.sprite.paste("#e2b5f1", (18,8,38,60))
        sleeve = Image.new("L", self.sprite.size)
        sleeve.paste(255, (21,19,34,30))
        opts = dict(self.camera, masks={"rest":{"body": self.sprite.getchannel("A"), "sleeve": sleeve}},
                    parents={"body":None, "sleeve":"body"})
        automatic = inspect({"rest":self.sprite}, self.pivot, self.out, **opts)
        self.assertEqual(automatic["frames"]["rest"]["review"], [])
        chosen = inspect({"rest":self.sprite}, self.pivot, self.out, focus=[["sleeve","body"]], **opts)
        self.assertIn("body / sleeve", chosen["frames"]["rest"]["review"][0])
        with self.assertRaisesRegex(ValueError, "distinguish"):
            inspect({"rest":self.sprite}, self.pivot, self.out, focus=[["sleeve","typo"]], **opts)

    def test_animated_cli_checks_all_frames_and_rejects_flat_screenshot(self):
        folder = self.root/"walk"
        folder.mkdir()
        self.sprite.save(folder/"00.png")
        self.sprite.paste("#e9c8c8", (18,8,38,60))
        self.sprite.save(folder/"01.png")
        def run(source, dest):
            return subprocess.run([sys.executable, "-B", str(SCRIPTS/"readability.py"), source,
                                   "--pivot","28","60","--background",self.bg,"--ground-y","100",
                                   "--out", self.root/dest], capture_output=True, cwd=self.root)
        proc = run(folder, "ok")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        state = json.loads(proc.stdout)
        self.assertEqual(state["frames_checked"], 2)
        self.assertEqual(state["review_frames"], ["1"])
        self.assertNotEqual(run(self.bg, "flat").returncode, 0)
        self.assertFalse((self.root/"flat").exists())


if __name__ == "__main__":
    unittest.main()
