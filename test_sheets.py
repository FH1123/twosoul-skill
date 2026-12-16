"""Check multi-sheet assembly, native height and common authoring mistakes."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent / "skills/fh-pixel-motion/scripts"))
from idle_demo import example
from proportions import freeze
from rig import verify
from sheet_regions import explain, separate
from sheets import unpack, native_guide


class SheetTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "layout.json"
        self.plan = None
        self.out = self.root / "assembly"
        self.sheet = Image.new("RGBA", (144, 100))
        self.sheet.paste("#234567", (2, 2, 18, 98))
        self.sheet.paste("#87abcd", (52, 12, 74, 19))
        self.sheet.paste("#ffa040", (98, 2, 101, 8))
        self.cfg = dict(
            version="test", view="side", facing="right", canvas=[112, 120],
            body_height_px=96, height_exclude=["tuft"], held_items=[],
            sheets=[dict(file="parts.png", grid=[3, 1], cells=["body", "arm", "tuft"])],
            parts=[dict(id="tuft", parent="body", at=[51, 8], pivot=[52, 13]),
                   dict(id="body", parent=None, at=[40, 12], pivot=[48, 58]),
                   dict(id="arm", parent="body", at=[52, 40], pivot=[54, 43])],
            tests=dict(fold=dict(angles=dict(arm=50)), reach=dict(angles=dict(arm=-55))))

    def build(self, ref=None):
        self.sheet.save(self.root / "parts.png")
        self.path.write_text(json.dumps(self.cfg), encoding="utf8")
        return unpack(self.path, self.out, ref, self.plan)

    def plan_first(self):
        self.cfg["base_layers"] = ["body", "arm"]
        for part, size in zip(self.cfg["parts"], ([3,6], [16,96], [22,7])):
            part["size"] = size
        self.plan = self.root / "plan.json"
        freeze(self.cfg, self.plan)

    def recorded_inputs(self):
        # Test fixtures only. No generator or user assets are used here.
        self.plan_first()
        self.cfg["structure"] = {"joints": {"arm": [3, 1]}}
        ref = self.root / "input.webp"
        Image.new("RGB", (40, 60), "#abcabc").save(ref, lossless=True)
        self.cfg["art_reference_sha256"] = hashlib.sha256(ref.read_bytes()).hexdigest()
        page = self.root / "parts.png"
        self.sheet.save(page)
        self.cfg["sheets"][0]["generated_sha256"] = hashlib.sha256(page.read_bytes()).hexdigest()
        return ref

    def test_recorded_page_and_scale_survive_assembly(self):
        enlarged = self.sheet.resize((288, 200), Image.Resampling.NEAREST)
        self.sheet = Image.new("RGBA", (289, 200))
        self.sheet.paste(enlarged)
        self.cfg["sheets"][0]["source_scale"] = 2
        report = self.build(self.recorded_inputs())
        self.assertEqual(report["body_height_px"], 96)
        rig = json.loads((self.out / "rig.json").read_text(encoding="utf8"))
        self.assertEqual(rig["art_reference_sha256"], self.cfg["art_reference_sha256"])
        for piece in rig["parts"]:
            origin = piece["source"]
            self.assertEqual(origin["sheet_sha256"], self.cfg["sheets"][0]["generated_sha256"])
            self.assertEqual(origin["source_scale"], 2)
        self.assertEqual(rig["parts"][2]["source"]["box"], [104, 24, 148, 38])
        self.assertEqual(report["proportions"]["measured"]["arm"]["size"], [22, 7])
        with Image.open(self.out/"check/base.png") as base, Image.open(self.out/"check/rest.png") as full:
            self.assertEqual(base.getpixel((52,9))[3], 0)
            self.assertEqual(full.getpixel((52,9))[3], 255)

    def test_freeze_precedes_generation_and_cannot_overwrite(self):
        self.plan_first()
        self.assertFalse((self.root/"parts.png").exists())
        self.cfg["parts"][1]["pivot"][1] += 1
        with self.assertRaises(FileExistsError):
            freeze(self.cfg, self.plan)
        with self.assertRaisesRegex(ValueError, "Layout changed.*body"):
            self.build()
        self.assertFalse(self.out.exists())

    def guided(self):
        guide = Image.new("RGBA", (112,120))
        guide.paste("red", (40,12,56,108))
        file = self.root/"native.png"
        guide.save(file)
        self.cfg["guide"] = dict(file=file.name,sha256=hashlib.sha256(file.read_bytes()).hexdigest())
        self.cfg["sheets"][0]["fit_axis"] = {"arm":"width", "tuft":"height"}
        self.sheet.paste((0,0,0,0),(48,0,144,100))
        self.sheet.paste("#87abcd",(50,12,94,26))
        self.sheet.paste("#ffa040",(98,2,107,20))
        self.plan_first()

    def test_block_covered_guide_region_and_keep_diagnostics(self):
        self.cfg["structure"] = {"joints":{"arm":[3,1]}, "guide_visibility":{
            "edge":{"layers":["body"],"points":[[54,42]],"radius":0}}}
        self.guided()
        with self.assertRaisesRegex(ValueError,"Guide visibility failed"):
            self.build()
        check = self.out / "check"
        report = json.loads((check/"joints.json").read_text())["guide_visibility"]
        self.assertEqual(report["regions"]["edge"]["misses"][0]["covered_by"], ["arm"])
        self.assertTrue((check/"reference-vs-rest.png").exists())

    def test_cannot_move_landmark_to_match_bad_assembly(self):
        self.cfg["structure"] = {"joints":{"arm":[3,1]}, "guide_visibility":{
            "edge":{"layers":["body"],"points":[[54,42]]}}}
        self.guided()
        self.cfg["structure"]["guide_visibility"]["edge"]["points"] = [[45,42]]
        with self.assertRaisesRegex(ValueError,"Layout changed"):
            self.build()

    def test_native_guide_and_different_scales_on_one_page(self):
        self.guided()
        result = self.build()
        self.assertTrue(result["reference_compared"])
        self.assertTrue(result["appearance"]["review"])
        for key in ("fold","reach"):
            self.assertGreater(result["occlusion"][key]["samples"],0)
        self.assertTrue((self.out/"check/reference-vs-rest.png").is_file())
        rig = json.loads((self.out/"rig.json").read_text())
        self.assertEqual([p["source"]["source_scale"] for p in rig["parts"]],[3,1,2])
        with Image.open(self.out/"check/rest.png") as rest:
            self.assertEqual(rest.getpixel((42,20))[:3],(35,69,103))
        self.sheet.save(self.out/"guide.png")
        with self.assertRaises(ValueError):
            verify(self.out/"rig.json",self.root/"retry","side","right")

    def test_no_guide_swap_or_unplanned_stretch(self):
        self.guided()
        self.sheet.paste("#87abcd",(50,26,94,39))
        with self.assertRaisesRegex(ValueError,"arm.size"):
            self.build()
        self.assertFalse(self.out.exists())
        Image.new("RGBA",(112,120),"red").save(self.root/"native.png")
        with self.assertRaisesRegex(ValueError,"transparent"):
            self.build()
        with self.assertRaisesRegex(ValueError,"guide.file"):
            native_guide({},self.root)

    def test_guide_hash_before_import(self):
        self.guided()
        with Image.open(self.root/"native.png") as source:
            changed = source.copy()
        changed.putpixel((43,25),(42,32,95,255))
        changed.save(self.root/"native.png")
        with self.assertRaisesRegex(ValueError,"guide SHA-256"):
            self.build()
        self.assertFalse(self.out.exists())

    def test_joint_cannot_connect_even_before_any_artwork_exists(self):
        self.cfg["structure"] = {"joints":{"arm":[3,1]}}
        self.cfg["parts"][2]["at"] = [68,40]
        with self.assertRaisesRegex(ValueError, "arm.*at most 0px"):
            self.plan_first()
        self.assertFalse(self.plan.exists())
        self.assertFalse((self.root/"parts.png").exists())

    def test_planned_contacts_are_not_relaxed_after_painting(self):
        self.cfg["structure"] = {"joints":{"arm":[3,2]}}
        self.plan_first()
        self.cfg["structure"]["joints"]["arm"] = [3,1]
        with self.assertRaisesRegex(ValueError, "Layout changed.*joint checks"):
            self.build()
        self.assertFalse(self.out.exists())

    def test_body_height_alone_cannot_hide_oversized_accessory_or_short_arm(self):
        self.plan_first()
        self.sheet.paste("#ffa040", (98, 2, 110, 8))
        self.sheet.paste((0,0,0,0), (65, 12, 74, 19))
        with self.assertRaisesRegex(ValueError, r"tuft.size.*12, 6.*3, 6.*arm.size"):
            self.build()
        self.assertFalse(self.out.exists())

    def test_plan_respects_an_intentional_large_accessory(self):
        self.sheet.paste("#ffa040", (98, 2, 110, 8))
        self.plan_first()
        self.cfg["parts"][0]["size"] = [12,6]
        self.plan = self.root/"updated.json"
        freeze(self.cfg, self.plan)
        self.assertEqual(self.build()["body_height_px"], 96)

    def test_shifted_sheet_requires_explicit_assignment_and_keeps_original_boxes(self):
        self.plan_first()
        # The arm passes over a grid line but is separated from the other components.
        self.sheet.paste((0,0,0,0), (52,12,74,19))
        self.sheet.paste("#87abcd", (34,12,56,19))
        report = explain(self.sheet, [3,1])
        self.assertEqual((report["components"], report["crossing"]), (3,1))
        with self.assertRaisesRegex(ValueError, "grid edge"):
            self.build()
        self.cfg["sheets"][0]["seeds"] = [[4,4], [35,13], [99,3]]
        result = self.build()
        self.assertEqual(result["proportions"]["measured"]["arm"]["size"], [22,7])
        rig = json.loads((self.out/"rig.json").read_text(encoding="utf8"))
        source = rig["parts"][2]["source"]
        self.assertEqual(source["box"], [34,12,56,19])
        self.assertEqual(source["seed"], [35,13])
        self.assertEqual(source["alpha_floor"], 1)
        self.assertEqual(source["sheet_sha256"], hashlib.sha256((self.root/"parts.png").read_bytes()).hexdigest())

    def test_overlapping_bounds_isolate_pixels_and_require_explicit_alpha_floor(self):
        page = Image.new("RGBA", (24,24))
        page.paste("#ffb004", (2,2,4,21))
        page.paste("#ffb004", (4,19,20,21))
        page.paste((46,125,160,190), (10,8,17,15))
        page.putpixel((6,22), (5,5,5,2))
        names, seeds = ["trim", "badge"], [[2,2],[12,9]]
        with self.assertRaisesRegex(ValueError, "Component count"):
            separate(page, names, seeds, 1)
        found = separate(page, names, seeds, 3)
        self.assertEqual(found[0][1], [2,2,20,21])
        self.assertEqual(found[0][0].getpixel((10,7))[3], 0)
        self.assertEqual(found[1][0].getpixel((2,1)), (46,125,160,190))
        for bad in ([[2,2],[3,5]], [[2,2],[5,6]]):
            with self.assertRaisesRegex(ValueError, "transparent or selects"):
                separate(page, names, bad, 3)
        for floor in (False, 0, 129):
            with self.assertRaises(ValueError):
                separate(page, names, seeds, floor)

    def test_diagonal_contact_merged_art_and_page_edges_are_not_silently_cut(self):
        page = Image.new("RGBA", (20,20))
        page.paste("#abcd12", (1,1,8,8))
        page.paste("#98fed5", (8,8,14,14))
        self.assertEqual(explain(page, [2,1])["components"], 1)
        with self.assertRaisesRegex(ValueError, "Component count"):
            separate(page, ["a","b"], [[3,3],[10,10]], 1)
        page.paste("#abcd12", (0,0,2,2))
        with self.assertRaisesRegex(ValueError, "source page edge"):
            separate(page, ["one"], [[3,3]], 1)

    def test_reopening_rig_rechecks_actual_layer_not_just_plan(self):
        self.plan_first()
        self.build()
        path = self.out/"layer-002.png"
        with Image.open(path) as src:
            changed = src.copy()
        changed.paste((0,0,0,0), (62,40,74,47))
        changed.save(path)
        with self.assertRaisesRegex(ValueError, "arm.size"):
            verify(self.out/"rig.json", self.out/"again", "side", "right")

    def test_rejects_unplanned_new_reference_and_changed_snapshot(self):
        ref = self.recorded_inputs()
        saved, self.plan = self.plan, None
        with self.assertRaisesRegex(ValueError, "Supply --plan"):
            self.build(ref)
        self.plan = saved
        record = json.loads(saved.read_text(encoding="utf8"))
        record["plan"]["parts"]["arm"]["size"][0] += 5
        saved.write_text(json.dumps(record), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "changed proportions"):
            self.build(ref)
        self.assertFalse(self.out.exists())

    def add_drink(self):
        page = Image.new("RGBA", (48, 16))
        page.paste("#eca387", (2, 2, 8, 7))
        page.paste("#ffaa00", (18, 2, 25, 14))
        page.paste("#eca387", (34, 2, 38, 10))
        page.save(self.root / "drink.png")
        self.cfg["sheets"].append(dict(file="drink.png", grid=[3, 1],
                                       cells=["grip", "cup", "relaxed"]))
        self.cfg["parts"].extend([
            dict(id="cup", parent="grip", pivot=[77, 43], at=[76, 37]),
            dict(id="grip", parent="arm", pivot=[73, 43], at=[72, 41])])
        self.cfg["held_items"] = [dict(forearm="arm", hand="grip", item="cup",
                                       empty_hand=dict(id="relaxed", at=[72, 41]))]

    def test_generated_pages_require_explicit_inventory(self):
        del self.cfg["held_items"]
        with self.assertRaisesRegex(ValueError, "held_items"):
            self.build(self.recorded_inputs())

    def test_generated_pages_require_structure(self):
        ref = self.recorded_inputs()
        del self.cfg["structure"]
        with self.assertRaisesRegex(ValueError, "structure"):
            self.build(ref)

    def test_rejects_combined_hand_and_drink_or_missing_hand(self):
        self.add_drink()
        for hand in ("cup", "arm", "missing"):
            self.cfg["held_items"][0]["hand"] = hand
            with self.assertRaisesRegex(ValueError, "separate forearm"):
                self.build()
        self.assertFalse(self.out.exists())

    def test_rejects_drink_pinned_to_forearm_or_reusing_grip(self):
        self.add_drink()
        self.cfg["parts"][-2]["parent"] = "arm"
        with self.assertRaisesRegex(ValueError, "attachment"):
            self.build()
        self.cfg["parts"][-2]["parent"] = "grip"
        self.cfg["held_items"][0]["empty_hand"]["id"] = "grip"
        with self.assertRaisesRegex(ValueError, "separate forearm"):
            self.build()

    def test_rejects_copy_of_grip_in_different_cell(self):
        self.add_drink()
        path = self.root / "drink.png"
        with Image.open(path) as page:
            updated = page.copy()
        updated.paste(updated.crop((0, 0, 16, 16)), (32, 0))
        updated.save(path)
        with self.assertRaisesRegex(ValueError, "Duplicate artwork"):
            self.build()

    def test_drink_isolated_grip_and_empty_hand(self):
        self.add_drink()
        self.cfg["tests"]["fold"].update(order=["tuft", "body", "arm", "grip", "cup"],
                                         angles=dict(arm=50, cup=-50))
        self.build()
        folder = self.out / "check"
        for key in ("rest", "fold", "reach"):
            with Image.open(folder / f"{key}-empty.png") as free, \
                    Image.open(folder / f"{key}-grip.png") as grip:
                self.assertNotEqual(free.tobytes(), grip.tobytes())
                for frame in (free, grip):
                    self.assertNotIn((255, 170, 0, 255), [c for _, c in frame.getcolors()])
        with Image.open(folder / "item-0.png") as cup, \
                Image.open(folder / "rest-grip.png") as grip, \
                Image.open(folder / "rest.png") as full:
            self.assertEqual(cup.getbbox(), (76, 37, 83, 49))
            self.assertEqual(grip.getpixel((77, 43)), (236, 163, 135, 255))
            self.assertEqual(full.getpixel((80, 43)), (255, 170, 0, 255))
        rig = json.loads((self.out / "rig.json").read_text(encoding="utf8"))
        self.assertEqual(rig["held_items"][0]["empty_hand"]["source"]["cell"], 3)

    def test_rejects_substituted_page_and_reference(self):
        ref = self.recorded_inputs()
        self.sheet.putpixel((6, 5), (55, 60, 70, 255))
        with self.assertRaisesRegex(ValueError, "generated_sha256"):
            self.build(ref)
        with self.assertRaisesRegex(ValueError, "art_reference_sha256"):
            self.build(self.root / "parts.png")
        with self.assertRaisesRegex(ValueError, "art-reference"):
            self.build()
        self.assertFalse(self.out.exists())

    def test_rejects_flat_reference_or_unrecorded_page(self):
        ref = self.recorded_inputs()
        sheet = self.cfg["sheets"][0]
        del sheet["generated_sha256"]
        with self.assertRaisesRegex(ValueError, "generated_sha256"):
            self.build(ref)
        self.cfg["art_reference_sha256"] = hashlib.sha256((self.root / "parts.png").read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError, "player reference"):
            self.build(self.root / "parts.png")

    def test_96px_body_keeps_accessory_and_padding(self):
        report = self.build()
        self.assertEqual(report["body_rows_inclusive"], [12, 107])
        self.assertEqual(report["body_height_px"], 96)
        with Image.open(self.out / "check/rest.png") as im:
            self.assertEqual(im.size, (112, 120))
            self.assertEqual(im.getbbox(), (40, 8, 74, 108))
            self.assertEqual(im.getpixel((54, 43)), (135, 171, 205, 255))
        with self.assertRaisesRegex(ValueError, "new output"):
            self.build()

    def test_detects_wrong_height(self):
        self.cfg["body_height_px"] = 120
        with self.assertRaisesRegex(ValueError, "96px, expected 120px"):
            self.build()
        self.assertFalse((self.out / "check/rest.png").exists())

    def test_rejects_overfull_grid(self):
        self.cfg["sheets"][0].update(grid=[5, 2], cells=list("abcdefghij"))
        with self.assertRaisesRegex(ValueError, "grid"):
            self.build()

    def test_rejects_cross_cell_art(self):
        self.sheet.paste("#abbccd", (45, 15, 51, 17))
        with self.assertRaisesRegex(ValueError, "grid edge"):
            self.build()

    def test_rejects_duplicate_ids_and_discarded_art(self):
        cells = self.cfg["sheets"][0]["cells"]
        cells[1] = "body"
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.build()
        cells[1] = None
        with self.assertRaisesRegex(ValueError, "blank slot"):
            self.build()

    def test_rejects_clipped_placement(self):
        self.cfg["parts"][2]["at"] = [100, 40]
        with self.assertRaisesRegex(ValueError, "clipped"):
            self.build()

    def test_21_layers_from_three_sheets_keep_pose_and_order(self):
        self.check_sheet_layout(group_by_structure=False)

    def test_mixed_grids_and_singleton_keep_pose_and_order(self):
        self.check_sheet_layout(group_by_structure=True)

    def check_sheet_layout(self, group_by_structure):
        fixture = example(self.root / "source")
        self.cfg = json.loads(fixture.read_text(encoding="utf8"))
        self.cfg.pop("reference")
        self.cfg.pop("reference_mode")
        self.cfg.update(canvas=[112, 112], sheets=[])
        parts = self.cfg["parts"]
        self.assertEqual(len(parts), 21)
        by_id = {part["id"]: part for part in parts}
        if group_by_structure:
            layouts = [
                (1, 1, ["head"]),
                (2, 2, ["chest", "hips", "pack", "hem"]),
                (4, 1, ["collar", "wrap", "tail", "tip"]),
                (3, 2, sum(self.cfg["idle"]["arms"], [])),
                (2, 3, sum(self.cfg["idle"]["legs"], [])),
            ]
        else:
            ids = list(by_id)
            layouts = [(3, 3, ids[i:i+9]) for i in range(0, len(ids), 9)]
        for index, (cols, rows, names) in enumerate(layouts):
            sheet = Image.new("RGBA", (120*cols, 120*rows))
            cells = [None] * (cols*rows)
            for i, name in enumerate(names):
                part = by_id[name]
                cells[i] = part["id"]
                with Image.open(fixture.parent / part.pop("file")) as layer:
                    box = layer.getbbox()
                    part["at"] = list(box[:2])
                    sheet.paste(layer.crop(box), (120*(i%cols)+2, 120*(i//cols)+2))
            file = f"sheet-{index}.png"
            sheet.save(self.root / file)
            self.cfg["sheets"].append(dict(file=file, grid=[cols, rows], cells=cells))
        self.build()
        with Image.open(fixture.parent / "stand.png") as original, Image.open(self.out / "check/rest.png") as rest:
            self.assertEqual(rest.tobytes(), original.tobytes())
        for name in ("fold", "reach"):
            self.assertTrue((self.out / f"check/{name}.png").is_file())
