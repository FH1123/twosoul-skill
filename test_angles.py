"""End-to-end tests for the isolated prop picker and rig angle convention."""
import base64
from io import BytesIO
import json
import math
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
SCRIPTS = ROOT / "skills" / "fh-pixel-motion" / "scripts"
SAMPLE = ROOT / "examples" / "angles" / "charm.png"
sys.path.insert(0, str(SCRIPTS))
import angles
from rig import pose, read_rig


class AngleSheet(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.sheet = self.base / "选角 1"
        self.manifest = self.sheet / "angles.json"

    def cli(self, *args, ok=True):
        proc = subprocess.run([sys.executable, "-B", str(SCRIPTS / "angles.py"), *args],
                              cwd=self.base, capture_output=True)
        if not ok:
            self.assertNotEqual(proc.returncode, 0)
            self.assertNotIn(b"Traceback", proc.stderr)
            return
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def generate(self):
        return self.cli("sheet", "--image", SAMPLE, "--source-deg", "0", "--out", self.sheet)

    def test_numbers_midpoints_and_wrap(self):
        for num in range(1, 13):
            deg = 30*(num-1)
            self.assertEqual(angles.choose(number=num), deg)
            self.assertEqual(angles.label(deg), str(num))
            pair = (num, num % 12 + 1)
            self.assertEqual(angles.choose(between=pair), deg+15)
            self.assertEqual(angles.choose(between=pair[::-1]), deg+15)
            self.assertEqual(angles.label(deg+15), f"{num}-{pair[1]}")
        self.assertEqual(angles.choose(number=1, nudge=-15), 345)
        self.assertEqual(angles.choose(degrees=390), 30)
        self.assertEqual(angles.choose(between=(12, 1), nudge=15), 0)
        for opts in (dict(between=(1, 3)), dict(number=0), dict(number=13),
                     dict(number=1, degrees=2), dict(degrees=float("nan"))):
            with self.assertRaises(ValueError):
                angles.choose(**opts)

    def test_read_short_replies_and_copied_selections_without_guessing(self):
        replies = [("装备选 3 号（60°）", 60), ("选 3", 60), ("3°", 3), ("3度", 3),
                   ("第３个", 60), ("③", 60), ("十二和一中间", 345), ("2-3", 45),
                   ("2 和 3 中间", 45), ("装备选 12 和 1 中间（345°）", 345),
                   ("装备选 1 号（0°）", 0), ("-15度", 345), ("第二格", 30)]
        for text, target in replies:
            self.assertEqual(angles.reply_direction(text), target, text)
        for ambiguous in ("选 3 号（90°）", "3和4", "0", "13", "一和六中间", "",
                          "再转一点", "不要手持", "不要显示", "选B", "B 的步子，3号"):
            with self.assertRaises(ValueError, msg=ambiguous):
                angles.reply_direction(ambiguous)

    def test_nearby_preview_wraps_and_preserves_sheet_and_chosen_angle(self):
        self.generate()
        initial = {f.name: f.read_bytes() for f in self.sheet.iterdir()}
        out = self.base/"小范围比较"
        result = self.cli("nearby", self.manifest, "--reply", "选一号", "--out", out)
        self.assertEqual(result, {"left": 345, "current": 0, "right": 15, "distinct": 3})
        self.assertEqual(angles.read_png(out/"nearby.png").size, (672, 240))
        self.assertFalse((out/"selection.json").exists())
        self.assertEqual(initial, {f.name: f.read_bytes() for f in self.sheet.iterdir()})
        test = self.cli("pick", self.manifest, "--reply", "装备选 2 和 3 中间（45°）",
                        "--out", self.base/"所选")
        self.assertEqual(test["target_cw"], 45)
        self.assertEqual(test["label"], "2-3")
        more = self.cli("nearby", self.manifest, "--degrees", "43.75", "--out", self.base/"自定义")
        self.assertEqual((more["left"], more["current"], more["right"]), (28.75, 43.75, 58.75))
        self.cli("pick", self.manifest, "--reply", "选3号（90°）", "--out", self.base/"冲突", ok=False)
        self.assertFalse((self.base/"冲突").exists())

    def test_offline_page_and_both_tables_show_same_angles(self):
        original = SAMPLE.read_bytes()
        meta = self.cli("sheet", "--full", "--image", SAMPLE, "--source-deg", "0",
                        "--out", self.sheet)
        self.assertEqual(meta["directions"]["12"], 330)
        html = (self.sheet / "angles.html").read_text(encoding="utf8")
        self.assertNotIn(str(self.base), html)
        encoded = json.loads(html.split("const tiles = ", 1)[1].split(";", 1)[0])
        self.assertEqual(len(encoded), 24)
        layer = angles.read_png(self.sheet / "layer.png")
        tables = [Image.open(self.sheet / n) for n in ("angles.png", "between.png")]
        for table in tables:
            self.addCleanup(table.close)
        for i, raw in enumerate(encoded):
            tile = angles.read_png(BytesIO(base64.b64decode(raw)))
            self.assertEqual(tile.size, (angles.ART,)*2)
            angle = i*15
            native, _ = angles.rotate(layer, meta, angle)
            resized = tile.crop(tile.getbbox())
            self.assertEqual(native.resize(resized.size, Image.Resampling.NEAREST).tobytes(),
                             resized.tobytes())
            row, col = divmod(i//2, 4)
            x = 12 + 220*col + (208-angles.ART)//2
            y = 12 + 228*row + 44 + (216-44-angles.ART)//2
            shown = tables[i%2].crop((x, y, x+angles.ART, y+angles.ART))
            board = Image.new("RGB", tile.size, "#23344c")
            board.paste(tile, (0,0), tile)
            self.assertEqual(shown.tobytes(), board.tobytes(), angle)
        self.assertEqual(original, SAMPLE.read_bytes())

    def test_only_main_chart_first_then_optional_extras_without_changing_it(self):
        meta = self.generate()
        initial = {p.name: p.read_bytes() for p in self.sheet.iterdir()}
        self.assertEqual(set(initial), {"angles.png", "angles.json", "layer.png"})
        extra = self.base/"optional"
        added = self.cli("extras", self.manifest, "--out", extra)
        self.assertEqual(added["board_sha256"], meta["board_sha256"])
        self.assertEqual(initial, {p.name: p.read_bytes() for p in self.sheet.iterdir()})
        full = self.base/"full"
        self.cli("sheet", "--full", "--image", SAMPLE, "--source-deg", "0", "--out", full)
        for name in ("angles.html", "between.png"):
            self.assertEqual((full/name).read_bytes(), (extra/name).read_bytes())
        self.assertEqual(initial["angles.png"], (full/"angles.png").read_bytes())
        (self.sheet/"angles.png").write_bytes(b"changed")
        self.cli("extras", self.manifest, "--out", self.base/"stale", ok=False)
        self.assertFalse((self.base/"stale").exists())

    @staticmethod
    def long_ribbon(length):
        """One-pixel thread with two visibly different ends."""
        im = Image.new("RGBA", (45, length+8))
        im.paste("#58a9b5", (22, 4, 23, length+4))
        im.paste("#ff5757", (10, 4, 35, 38))
        im.paste("#ffcb45", (10, length-30, 35, length+4))
        return im

    def test_long_item_bounded_preview_each_end_visible_and_native_pick(self):
        ribbon = self.long_ribbon(2048)
        file = self.base/"long.png"
        ribbon.save(file)
        meta = self.cli("sheet", "--image", file, "--source-deg", "0", "--pivot", "22", "2043",
                        "--out", self.sheet)
        native = angles.read_png(self.sheet/"layer.png")
        self.assertEqual(meta["native_crop_size"], [25, 2048])
        self.assertEqual(native.tobytes(), ribbon.crop(ribbon.getbbox()).tobytes())
        with patch.object(angles, "coverage_tile", wraps=angles.coverage_tile) as renderer:
            tiles = angles.thumbnails(native, meta, range(0, 360, 15))
            self.assertEqual(renderer.call_count, 24)
            self.assertEqual(len({id(call.args[0]) for call in renderer.call_args_list}), 1)
            for call in renderer.call_args_list:
                self.assertLessEqual(max(call.args[0].size), 3*angles.USABLE)
        for angle, tile in tiles.items():
            with self.subTest(angle=angle):
                x0, y0, x1, y1 = tile.getbbox()
                self.assertGreaterEqual(min(x0, y0, tile.width-x1, tile.height-y1), angles.INSET)
                colors = tile.getcolors(maxcolors=angles.ART**2)
                self.assertTrue(any(r > 230 and g < 120 and a for _, (r,g,b,a) in colors))
                self.assertTrue(any(r > 230 and g > 180 and a for _, (r,g,b,a) in colors))
                # No missing stretches of the thread in its major projection.
                projection = tile.getprojection()[0 if x1-x0 > y1-y0 else 1]
                self.assertTrue(all(projection[x0:x1] if x1-x0 > y1-y0 else projection[y0:y1]))
                self.assertAlmostEqual(math.hypot(x1-x0, y1-y0), angles.USABLE, delta=4)
        trio = angles.thumbnails(native, meta, (345, 0, 15))
        for d, tile in trio.items():
            self.assertEqual(tile.tobytes(), tiles[d].tobytes())
        for number, expected in [(1, native), (4, native.transpose(Image.Transpose.ROTATE_270))]:
            out = self.base/f"picked-{number}"
            pick = self.cli("pick", self.manifest, "--number", str(number), "--out", out)
            self.assertEqual(pick["native_scale"], 1)
            self.assertEqual(pick["original_pivot"], [22, 2043])
            self.assertEqual(pick["selected_size"], list(expected.size))
            selected = angles.read_png(out/"selected.png")
            self.assertEqual(selected.tobytes(), expected.tobytes())
        self.assertEqual(angles.read_png(file).tobytes(), ribbon.tobytes())

    def test_one_pixel_diagonal_remains_visible_in_oblique_projections(self):
        for w, h in ((80, 81), (1120, 1120), (1, 2048)):
            crop = Image.new("RGBA", (w,h))
            ImageDraw.Draw(crop).line((0,h-1,w-1,0), "#ffe772", 1)
            meta = dict(source_cw=24.3, pivot=(1022,1026), crop_origin=(0,0))
            for d, tile in angles.thumbnails(crop, meta, range(0, 360, 15)).items():
                with self.subTest(size=crop.size, angle=d):
                    x0, y0, x1, y1 = tile.getbbox()
                    self.assertGreaterEqual(min(x0, y0, tile.width-x1, tile.height-y1), angles.INSET)
                    axis = 0 if x1-x0 >= y1-y0 else 1
                    self.assertTrue(all(tile.crop(tile.getbbox()).getprojection()[axis]))

    def test_long_rig_uses_native_pixels_when_reassembled(self):
        anchor, size = [360, 360], (720, 720)
        prop = Image.new("RGBA", size)
        prop.paste(self.long_ribbon(612), (338, 50))
        prop.save(self.base/"prop.png")
        parent = Image.new("RGBA", size)
        parent.paste("#806533", (340,340,380,380))
        parent.save(self.base/"parent.png")
        path = self.base/"rig.json"
        path.write_text(json.dumps(dict(version="1", view="side", facing="right",
            reference_mode="parts", parts=[
                dict(id="base", file="parent.png", pivot=anchor, parent=None),
                dict(id="ribbon", file="prop.png", pivot=anchor, parent="base")
            ])), encoding="utf8")
        self.cli("sheet", "--rig", path, "--part", "ribbon", "--source-deg", "0",
                 "--out", self.sheet)
        out = self.base/"chosen"
        pick = self.cli("pick", self.manifest, "--reply", "2和3中间", "--parent-deg", "20",
                        "--out", out)
        _, _, nodes = read_rig(path)
        masks = {}
        pose(nodes, {"base": 20, "ribbon": pick["local_cw"]}, layers=masks)
        whole = Image.new("L", size)
        selected = angles.read_png(out/"selected.png")
        self.assertGreater(min(selected.size), 400)
        whole.paste(selected.getchannel("A"), tuple(a-b for a,b in zip(anchor, pick["preview_pivot"])))
        self.assertEqual(whole.tobytes(), masks["ribbon"].tobytes())
        self.assertEqual(nodes["ribbon"]["image"].tobytes(), prop.tobytes())

    def test_orientation_from_oblique_source_and_canonical_directions(self):
        self.assertAlmostEqual(angles.source_direction(None, (10,10,15,5)), 45.0)
        self.assertEqual(angles.source_direction(None, (10,10,10,15)), 180.0)
        self.assertEqual(angles.source_direction(None, (10,10,5,10)), 270.0)
        layer = Image.new("RGBA", (22, 16))
        layer.paste("#00a090", (4, 6, 17, 9))
        layer.paste("#ff1000", (14, 6, 17, 9))
        image = self.base / "side.png"
        layer.save(image)
        meta = self.cli("sheet", "--image", image, "--axis", "4", "7", "16", "7",
                        "--pivot", "4", "7", "--out", self.sheet)
        crop = angles.read_png(self.sheet / "layer.png")
        for deg, tip in [(0,(1,0)), (90,(12,1)), (180,(1,12)), (270,(0,1))]:
            tile, pivot = angles.rotate(crop, meta, deg)
            self.assertEqual(tile.getpixel(tip), (255,16,0,255))
            self.assertEqual(tile.getpixel(tuple(pivot)), (0,160,144,255))
            self.assertEqual(sorted(tile.size), [3,13])
        selected = self.cli("pick", self.manifest, "--number", "4", "--out", self.base/"id")
        self.assertEqual(selected["local_cw"], 0)
        self.assertEqual(angles.read_png(self.base/"id/selected.png").tobytes(), crop.tobytes())

    def test_rig_uses_original_pivot_and_compensates_for_parent(self):
        size = (108, 108)
        anchor = [54, 54]
        group = Image.new("RGBA", size)
        group.paste("#2695d1", (49,49,60,60))
        group.save(self.base/"parent.png")
        prop = Image.new("RGBA", size)
        prop.paste(angles.read_png(SAMPLE), (43,24))
        prop.save(self.base/"prop.png")
        parts = [dict(id="parent", file="parent.png", parent=None, pivot=anchor),
                 dict(id="jade", file="prop.png", parent="parent", pivot=anchor)]
        path = self.base/"rig.json"
        path.write_text(json.dumps(dict(version="1", view="side", facing="right",
                                        reference_mode="parts", parts=parts)), encoding="utf8")
        self.cli("sheet", "--rig", path, "--part", "jade", "--source-deg", "0",
                 "--out", self.sheet)
        out = self.base/"选中的挂件"
        picked = self.cli("pick", self.manifest, "--between", "2", "3", "--parent-deg", "20",
                          "--out", out)
        self.assertEqual(picked["original_pivot"], anchor)
        self.assertEqual(picked["target_cw"], 45)
        self.assertEqual(picked["local_cw"], 25)
        _, _, nodes = read_rig(path)
        masks = {}
        pose(nodes, {"parent":20, "jade":picked["local_cw"]}, layers=masks)
        selection = angles.read_png(out/"selected.png")
        pasted = Image.new("L", size)
        at = tuple(a-b for a,b in zip(anchor, picked["preview_pivot"]))
        pasted.paste(selection.getchannel("A"), at)
        self.assertEqual(masks["jade"].tobytes(), pasted.tobytes())
        self.assertEqual(angles.read_png(self.base/"prop.png").tobytes(), prop.tobytes())

    def test_invalid_inputs_stale_files_and_overwrite_rejected(self):
        for color in ("#ffffffff", "#00000000"):
            path = self.base/"invalid.png"
            Image.new("RGBA", (8,8), color).save(path)
            self.cli("sheet", "--image", path, "--source-deg", "0", "--out", self.sheet, ok=False)
        for flags in ((), ("--axis", "1","2","1","2"), ("--axis", "1","2","99","1"),
                      ("--source-deg", "nan"), ("--source-deg", "0", "--pivot", "-1", "10")):
            self.cli("sheet", "--image", SAMPLE, *flags, "--out", self.sheet, ok=False)
        self.assertFalse(self.sheet.exists())
        self.generate()
        before = self.manifest.read_bytes()
        self.cli("sheet", "--image", SAMPLE, "--source-deg", "90", "--out", self.sheet, ok=False)
        self.assertEqual(self.manifest.read_bytes(), before)
        out = self.base/"bad"
        self.cli("pick", self.manifest, "--between", "3", "5", "--out", out, ok=False)
        (self.sheet/"layer.png").write_bytes(SAMPLE.read_bytes())
        self.cli("pick", self.manifest, "--number", "2", "--out", out, ok=False)
        self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
