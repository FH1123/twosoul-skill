"""Check rigid parent propagation and deliberately broken skeletons."""
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).parent / "skills" / "fh-pixel-motion" / "scripts"))
from rig import load_image, read_rig, read_rig_part, pose, verify


class RigTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.path = self.folder / "rig.json"
        self.out = self.folder / "preview"
        self.spec = {
            "version": "v1", "view": "side", "facing": "right",
            "reference": "ref.png", "parts": [],
            "tests": {"reach": {"angles": {"arm": -90}},
                      "fold": {"angles": {"arm": 90, "end": -90}}}
        }
        base = Image.new("RGBA", (32, 32))
        for i, (name, parent, pivot, rect) in enumerate([
            ("body", None, [16, 16], (13, 10, 17, 19)),
            ("arm", "body", [16, 12], (16, 12, 22, 13)),
            ("end", "arm", [21, 12], (21, 12, 25, 13))
        ]):
            layer = Image.new("RGBA", base.size)
            layer.paste((50, 60, 70 + i, 255), rect)
            layer.save(self.folder / (name + ".png"))
            base.alpha_composite(layer)
            self.spec["parts"].append(dict(id=name, parent=parent, pivot=pivot, file=name+".png"))
        base.save(self.folder / "ref.png")
        self.write()

    def write(self):
        self.path.write_text(json.dumps(self.spec), encoding="utf8")

    def test_isolated_preview_reads_only_item_and_still_checks_rig_topology(self):
        with patch("rig.load_image", wraps=load_image) as decode:
            part = read_rig_part(self.path, "end")
            self.assertEqual(part["pivot"], [21, 12])
            self.assertEqual([call.args[1] for call in decode.call_args_list], ["end.png"])
        with self.assertRaisesRegex(ValueError, "Unknown part"):
            read_rig_part(self.path, "unknown")
        self.spec["parts"][1]["parent"] = "end"
        self.write()
        with self.assertRaisesRegex(ValueError, "Cycle"):
            read_rig_part(self.path, "body")

    def test_preview_checks_related_layers_and_rejects_copied_art(self):
        self.spec["parts"].append(dict(id="charm", parent="end", pivot=[22,12], file="charm.png"))
        self.spec["held_items"] = [dict(forearm="arm", hand="end", item="charm",
                                        empty_hand=dict(id="empty", file="empty.png"))]
        self.write()
        for name, color in (("charm", "#80d99d"), ("empty", "#c0a466")):
            layer = Image.new("RGBA", (32,32))
            layer.paste(color, (22,12,24,21))
            layer.save(self.folder / (name + ".png"))
        with patch("rig.load_image", wraps=load_image) as decode:
            read_rig_part(self.path, "charm")
            self.assertEqual([call.args[1] for call in decode.call_args_list],
                             ["arm.png", "end.png", "charm.png", "empty.png"])
        with self.assertRaisesRegex(ValueError, "detached item"):
            read_rig_part(self.path, "end")
        self.spec["parts"][-1]["file"] = "end.png"
        self.write()
        with self.assertRaisesRegex(ValueError, "Duplicate artwork"):
            read_rig_part(self.path, "charm")
        with self.assertRaisesRegex(ValueError, "Duplicate artwork"):
            read_rig(self.path)

    def test_parts_assemble_without_a_reference_then_lock(self):
        self.spec.pop("reference")
        self.spec["reference_mode"] = "parts"
        self.write()
        report = verify(self.path, self.out, "side", "right")
        self.assertFalse(report["reference_compared"])
        self.assertFalse((self.out/"reference-vs-rest.png").exists())
        with Image.open(self.out/"rest.png") as result, Image.open(self.folder/"ref.png") as expected:
            self.assertEqual(result.tobytes(), expected.tobytes())
        self.spec.update(reference="preview/rest.png", reference_mode="exact")
        self.write()
        locked = verify(self.path, self.folder/"locked", "side", "right")
        self.assertTrue(locked["reference_compared"])

    def test_parts_never_silently_skip_a_reference(self):
        self.spec.update(reference_mode="parts")
        self.write()
        with self.assertRaisesRegex(ValueError, "Omit reference"):
            read_rig(self.path)
        self.spec.pop("reference_mode")
        self.spec.pop("reference")
        self.write()
        with self.assertRaisesRegex(ValueError, "Missing reference"):
            read_rig(self.path)

    def test_visibility_after_pose_specific_layer_order(self):
        # A neck patch behind the body can vanish despite a valid attachment.
        neck = Image.new("RGBA",(32,32))
        neck.paste("orange",(14,11,16,13))
        neck.save(self.folder/"neck.png")
        self.spec["reference_mode"] = "design"
        self.spec["parts"].append(dict(id="neck",parent="body",pivot=[15,12],file="neck.png"))
        self.spec["structure"] = {"joints":{"neck":[2,2]}, "visible":{"neck":1}}
        self.spec["tests"]["reach"]["order"] = ["neck","body","arm","end"]
        self.write()
        with self.assertRaisesRegex(ValueError,"reach: neck visible pixels 0"):
            verify(self.path, self.out, "side", "right")
        self.assertFalse(self.out.exists())
        del self.spec["tests"]["reach"]["order"]
        self.write()
        report = verify(self.path, self.out, "side", "right")
        self.assertEqual(report["structure"]["fold"]["visible_pixels"]["neck"], 4)

    def test_small_gap_beside_valid_contact(self):
        self.spec["structure"] = {"joints":{"arm":[2,1]}, "solid":{"arm":[0,0,2,2]}}
        self.write()
        with self.assertRaisesRegex(ValueError, "rest: exposed gap at arm"):
            verify(self.path,self.out,"side","right")
        self.spec["structure"]["solid"]["arm"] = [0,0,1,1]
        self.write()
        self.assertEqual(len(verify(self.path,self.out,"side","right")["structure"]),3)

    def test_parts_canvas_must_match(self):
        self.spec.pop("reference")
        self.spec["reference_mode"] = "parts"
        self.write()
        Image.new("RGBA", (31,32)).save(self.folder/self.spec["parts"][-1]["file"])
        with self.assertRaisesRegex(ValueError, "Canvas mismatch"):
            read_rig(self.path)

    def test_fk_and_roundtrip(self):
        report = verify(self.path, self.out, "side", "right")
        self.assertEqual(report["joints"]["fold"]["end"], [16, 17])
        self.assertEqual(report["joints"]["reach"]["end"], [16, 7])
        with Image.open(self.out/"fold.png") as im:
            self.assertEqual(im.getpixel((19, 17)), (50, 60, 72, 255))
        with Image.open(self.out/"reach.png") as im:
            self.assertEqual(im.getpixel((16, 4)), (50, 60, 72, 255))
        self.assertEqual(json.loads((self.out/"joints.json").read_text()), report)
        for pose_name in ("rest", "fold", "reach"):
            with Image.open(self.out / (pose_name + "-joints.png")) as overlay:
                self.assertEqual(overlay.size, (192, 192))
                self.assertEqual(overlay.getpixel((98, 98)), (255, 117, 106, 255))
        with self.assertRaises(ValueError):
            verify(self.path, self.out, "side", "right")

    def test_reject_unsupported_even_when_request_matches_rig(self):
        for view, facing in [("top", "down"), ("front", "front"), ("side", "left")]:
            with self.subTest(view=view, facing=facing):
                self.spec.update(view=view, facing=facing)
                self.write()
                with self.assertRaisesRegex(ValueError, "side/right"):
                    verify(self.path, self.out, view, facing)
                self.assertFalse(self.out.exists())

    def test_reject_relabeling_the_request_only(self):
        self.spec.update(view="top", facing="down")
        self.write()
        with self.assertRaisesRegex(ValueError, "differs"):
            verify(self.path, self.out, "side", "right")
        self.assertFalse(self.out.exists())

    def test_reject_wrong_game_view(self):
        for view, facing in [("front", "right"), ("side", "left")]:
            with self.assertRaisesRegex(ValueError, "view or facing"):
                verify(self.path, self.out, view, facing)
        self.assertFalse(self.out.exists())

    def test_cycle(self):
        self.spec["parts"][1]["parent"] = "end"
        self.write()
        with self.assertRaisesRegex(ValueError, "Cycle"):
            read_rig(self.path)

    def test_missing_pixels(self):
        self.spec["parts"].pop()
        self.write()
        with self.assertRaisesRegex(ValueError, "Rest pose"):
            verify(self.path, self.out, "side", "right")

    def test_inert_pose(self):
        self.spec["tests"]["fold"] = self.spec["tests"]["reach"]
        self.write()
        with self.assertRaisesRegex(ValueError, "distinct"):
            verify(self.path, self.out, "side", "right")

    def test_design_is_a_visual_reference(self):
        self.spec["reference_mode"] = "design"
        self.write()
        with Image.open(self.folder / "ref.png") as ref:
            modified = ref.copy()
        modified.putpixel((13, 10), (14, 15, 16, 255))
        modified.save(self.folder / "ref.png")
        report = verify(self.path, self.out, "side", "right")
        self.assertEqual(report["reference_difference_box"], [13, 10, 14, 11])
        self.assertIn("part completeness", report["review_required"])
        with Image.open(self.out / "reference-vs-rest.png") as preview:
            self.assertEqual(preview.size, (66, 32))
            self.assertNotEqual(preview.getpixel((13, 10)), preview.getpixel((47, 10)))

    def test_order_and_reuse(self):
        _, _, nodes = read_rig(self.path)
        first, _ = pose(nodes, {})
        swapped, _ = pose(nodes, {}, ["body","end","arm"])
        self.assertNotEqual(first.getpixel((21, 12)), swapped.getpixel((21, 12)))
        second, _ = pose(nodes, {})
        self.assertEqual(first.tobytes(), second.tobytes())


if __name__ == "__main__":
    unittest.main()
