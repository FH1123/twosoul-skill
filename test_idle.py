"""Check shared motion on two different bodies and a deliberately broken elbow."""
import json
import math
from pathlib import Path
import sys
import subprocess
from unittest.mock import patch
import unittest
from tempfile import TemporaryDirectory
from PIL import Image, ImageChops, ImageSequence, ImageStat

sys.path.insert(0, str(Path(__file__).parent / "skills/fh-pixel-motion/scripts"))
from idle import Idle, N, export, pivot
from idle_demo import example
from islands import inspect_frame
from regions import inspect


class IdleTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = example(self.root/"courier")

    def test_idle_uses_the_same_parts_as_the_assembled_stand(self):
        original = Idle(self.path)
        cfg = json.loads(self.path.read_text(encoding="utf8"))
        cfg.pop("reference")
        cfg["reference_mode"] = "parts"
        self.path.write_text(json.dumps(cfg),encoding="utf8")
        assembled = Idle(self.path)
        self.assertEqual(original.size, assembled.size)
        for i in (0, 12, 36):
            self.assertEqual(original.solve(i), assembled.solve(i))

    def test_idle_rechecks_planned_visible_layers(self):
        cfg = json.loads(self.path.read_text())
        with Image.open(self.path.parent / cfg["reference"]) as guide:
            x, y = next((x,y) for y in range(guide.height) for x in range(guide.width)
                        if guide.getpixel((x,y))[3] >= 128)
        cfg.setdefault("structure", {})["guide_visibility"] = {
            "top":{"layers":["shinN"],"points":[[x,y]]}}
        self.path.write_text(json.dumps(cfg))
        with self.assertRaisesRegex(ValueError, "Guide visibility failed"):
            Idle(self.path)

    def test_chains_and_feet(self):
        for path in (self.path, example(self.root/"traveller", True)):
            rig = Idle(path)
            self.assertEqual(rig.solve(0), rig.solve(N))
            for i in range(N):
                state = rig.solve(i)
                for a, b, c in rig.arms + rig.legs:
                    for joint, child in ((a,b),(b,c)):
                        self.assertAlmostEqual(math.dist(state[joint][:2], state[child][:2]),
                                               math.dist(rig.p[joint], rig.p[child]))
                for _, _, shoe in rig.legs:
                    self.assertEqual(state[shoe][:2], rig.p[shoe])
            self.assertNotEqual(rig.solve(12)["shinN"][0], rig.solve(36)["shinN"][0])

    def test_neck_is_a_real_link_and_a_mid_cycle_break_blocks_export(self):
        spec = json.loads(self.path.read_text())
        spec["reference_mode"] = "design"
        spec["idle"]["body"].insert(2, "neck")
        head = next(p for p in spec["parts"] if p["id"] == "head")
        head["parent"] = "neck"
        neck = Image.new("RGBA",(112,112))
        neck.paste("orange",(60,50,67,59))
        neck.save(self.path.parent/"neck.png")
        spec["parts"].insert(spec["parts"].index(head),
                             dict(id="neck",file="neck.png",parent="chest",pivot=[63,56]))
        self.path.write_text(json.dumps(spec))
        rig = Idle(self.path)
        self.assertNotEqual(rig.solve(10)["neck"],rig.solve(35)["neck"])
        rig.raster(rig.solve(10))
        solve = rig.solve
        def broken(k):
            state = solve(k)
            if k == 13:
                x,y,a,scale = state["neck"]
                state["neck"] = (x+20,y,a,scale)
            return state
        rig.solve = broken
        with self.assertRaisesRegex(ValueError, "Frame 14: .*neck"):
            rig.cycle()

    def test_cli_requires_visual_stage_and_keys_are_real_cycle_poses(self):
        from idle import __file__ as cli
        folder = self.root/"试摆"
        proc = subprocess.run([sys.executable, "-B", cli, self.path, "--out", folder], capture_output=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(folder.exists())
        with patch.object(Idle, "cycle", side_effect=AssertionError("rendered too early")):
            report = export(self.path, folder, poses_only=True)
            self.assertTrue(report["visual_review_required"])
            self.assertEqual(len(report["keys"]), 5)
            self.assertFalse((folder/"idle.gif").exists())
            with self.assertRaisesRegex(ValueError, "Recheck"):
                export(self.path, self.root/"changed", amount=0.7, reviewed=folder)
        frames = export(self.path, self.root/"valid", reviewed=folder)
        for n in report["keys"]:
            with Image.open(folder/f"key-{n:02d}.png") as frame:
                self.assertEqual(frame.tobytes(), frames[n].tobytes())
        Image.new("RGB", (480,270)).save(folder/"key-00-scene.png")
        with self.assertRaisesRegex(ValueError, "changed pose"):
            export(self.path, self.root/"invalid", reviewed=folder)
        self.assertFalse((self.root/"invalid").exists())

    def test_custom_pose_set_gets_a_fixed_scene_per_key(self):
        from readability import inspect as inspect_poses
        rig = Idle(self.path)
        frames = {str(k):rig.raster(rig.solve(k)) for k in (0,15,39)}
        report = inspect_poses(frames, pivot(rig), self.root, save_poses=True)
        self.assertEqual(len(list(self.root.glob("pose-*-scene.png"))),3)
        for i, frame in enumerate(frames.values(),1):
            x,y = report["origin"]
            with Image.open(self.root/f"pose-{i:02d}-scene.png") as scene:
                sample = scene.crop((x,y,x+frame.width,y+frame.height)).convert("RGBA")
                sample.putalpha(frame.getchannel("A"))
                self.assertFalse(ImageChops.difference(sample.convert("RGBa"),
                                                       frame.convert("RGBa")).getbbox(alpha_only=False))

    def test_motion_atlas_and_timing(self):
        cfg = json.loads(self.path.read_text())
        cfg["idle"]["visibility"] = {"eye":{"layers":["head"],"points":[[68,45]]}}
        self.path.write_text(json.dumps(cfg))
        out = self.root/"out"
        frames = export(self.path,out)
        data = json.loads((out/"idle.json").read_text())
        checks = json.loads((out/"review.json").read_text())
        self.assertEqual(set(checks["structure"]), {"rest","fold","reach"})
        self.assertTrue(checks["native"]["has_transparency"])
        self.assertFalse(checks["preview"]["has_transparency"])
        self.assertIn("joint_armN", checks["preview"]["regions"])
        self.assertEqual(checks["occlusion"]["checked_frames"],48)
        self.assertEqual(checks["occlusion"]["anchors"][0][0],"eye")
        self.assertTrue(any(a[0]=="auto/head" for a in checks["occlusion"]["anchors"]))
        self.assertFalse(checks["appearance"]["review"])
        for source in ("native","preview"):
            self.assertIn("shoulder", checks[source]["regions"])
            self.assertIn("review", checks[source]["head_cadence"])
        motion = checks["joint_motion"]
        self.assertEqual(len(motion["angles_deg"]), N)
        self.assertIn("knee/shinN", motion["angles_deg"][0])
        self.assertIn("ankle/shoeF", motion["angles_deg"][0])
        self.assertTrue(motion["loop"])
        self.assertIn("loop_step", checks["native"]["regions"]["head_core"])
        self.assertEqual((data["total_ms"],len(data["joints"])),(2400,48))
        with Image.open(out/"idle.gif") as gif:
            self.assertEqual([fr.info["duration"] for fr in ImageSequence.Iterator(gif)], [50]*48)
        with Image.open(out/"idle.png") as atlas:
            for k, frame in enumerate(frames):
                w,h = frame.size
                x,y = (k%8)*w, (k//8)*h
                self.assertEqual(atlas.crop((x,y,x+w,y+h)).tobytes(), frame.tobytes())
                self.assertEqual(set(frame.getchannel("A").tobytes()), {0,255})
                self.assertEqual(inspect_frame(frame), [])
        r = inspect(out/"frames", {"shoulder":(50,52,68,63),"knees":(46,80,81,94),
                                    "soles":(39,102,86,105)}, tick=50, loop=True)["regions"]
        self.assertTrue(r["soles"]["static"])
        for name in ("knees","shoulder"):
            self.assertLess(r[name]["longest_hold"]["ms"], 250)
        with self.assertRaisesRegex(ValueError,"new output"):
            export(self.path,out)

    def test_motion_detail_and_preview_integrity(self):
        from detail import compare, edge_rms
        from rig import pose
        for name, path in (("small",self.path), ("large",example(self.root/"long", True))):
            rig = Idle(path)
            stand = pose(rig.parts,{})[0]
            out = self.root/name
            frames = export(path,out)
            detail = json.loads((out/"review.json").read_text())["detail"]
            self.assertEqual(detail["webp_exact_frames"], N)
            self.assertGreater(min(detail["native_vs_stand"]["body"]), .80)
            self.assertEqual(set(detail["gif_vs_native"]), {"body","head","chest","waist"})
            # Compare on the same motion and silhouette with only the sampler changed.
            rig.sampling = "soft"
            samples = list(range(0,N,4))
            soft = sum(edge_rms(rig.raster(rig.solve(k))) for k in samples)
            self.assertGreater(sum(edge_rms(frames[k]) for k in samples), soft*1.08)
            self.assertGreater(len({f.tobytes() for f in frames}), 40)
            with Image.open(out/"idle.webp") as preview:
                x,y = pivot(rig)
                origin = preview.width//2-x, round(221*preview.height/270)-y
            Image.new("RGBA",stand.size,"white").save(out/"frames/04.png")
            with self.assertRaisesRegex(ValueError,"frame 5"):
                compare(out,stand,origin,50,N,{})

    def test_face_preserves_a_real_occluder(self):
        cfg = json.loads(self.path.read_text())
        cfg["idle"]["visibility"] = {"eye":{"layers":["head"],"points":[[68,45]],"radius":0}}
        self.path.write_text(json.dumps(cfg))
        rig = Idle(self.path)
        state = rig.solve(0)
        x,y = rig.face_origin(state)
        # A foreground sprite must still cover a protected eye.
        full = rig.parts["collar"]["image"].copy()
        full.paste("#ff00ff",(x,y,x+5,y+5))
        bounds = full.getbbox()
        rig.tiles["collar"] = (bounds,full.crop(bounds))
        self.assertEqual(rig.raster(state).getpixel((x+2,y+2)),(255,0,255,255))
        self.assertEqual(rig.pose_checks["occlusion"][0]["covered_by"],["collar"])

    def test_missing_joint_even_behind_coat(self):
        spec = json.loads(self.path.read_text())
        spec['reference_mode'] = 'design'
        self.path.write_text(json.dumps(spec))
        path = self.path.parent/"elbowN.png"
        with Image.open(path) as src:
            layer = src.copy()
        layer.paste((0,0,0,0), (0,0,112,71))
        layer.save(path)
        out = self.root/"broken"
        with self.assertRaisesRegex(ValueError, "armN/elbowN"):
            export(self.path,out)
        self.assertFalse(out.exists())

    def test_invalid_mapping(self):
        spec = json.loads(self.path.read_text())
        spec['idle']['arms'][1] = spec['idle']['arms'][0]
        self.path.write_text(json.dumps(spec))
        with self.assertRaisesRegex(ValueError,"duplicate"):
            Idle(self.path)

    def test_face_choices_keep_identical_motion(self):
        out = self.root/"compare"
        soft,crisp = export(self.path,out,face="both")
        a,b = [json.loads((out/name/"idle.json").read_text()) for name in ("soft","crisp")]
        self.assertEqual(a["joints"],b["joints"])
        self.assertEqual((a["face_mode"],b["face_mode"]),("soft","crisp"))
        rig = Idle(self.path)
        self.assertEqual(len(soft),48)
        for k,(aa,bb) in enumerate(zip(soft,crisp)):
            x,y = rig.face_origin(rig.solve(k))
            w,h = rig.face.size
            aa = aa.copy()
            aa.paste(bb.crop((x,y,x+w,y+h)),(x,y))
            self.assertEqual(aa.tobytes(),bb.tobytes())
        self.assertNotEqual((out/"soft/idle.png").read_bytes(),(out/"crisp/idle.png").read_bytes())
        self.assertFalse((out/"detail.gif").exists())
        self.assertFalse((out/"choice.gif").exists())
        for filename in ("scene.gif","soft/idle.gif","crisp/idle.gif"):
            with Image.open(out/filename) as im:
                self.assertEqual(im.size,(480,270))
                self.assertEqual([fr.info["duration"] for fr in ImageSequence.Iterator(im)], [50]*48)

    def test_comparison_needs_real_face_region(self):
        spec = json.loads(self.path.read_text())
        spec["idle"].pop("face_box")
        self.path.write_text(json.dumps(spec))
        out = self.root/"no-face"
        with self.assertRaisesRegex(ValueError,"face_box"):
            export(self.path,out,face="both")
        self.assertFalse(out.exists())

    def test_native_face_pixels_survive_palette_and_motion(self):
        for path in (self.path, example(self.root/"tall", True)):
            rig = Idle(path)
            out = path.parent/"motion"
            frames = export(path, out)
            origins = set()
            with Image.open(out/"idle.gif") as gif:
                for k,frame in enumerate(frames):
                    x,y = rig.face_origin(rig.solve(k))
                    origins.add((x,y))
                    box = (x,y,x+rig.face.width,y+rig.face.height)
                    gif.seek(k)
                    px,py = pivot(rig)
                    dx,dy = gif.width//2-px,round(221*gif.height/270)-py
                    decoded = gif.convert("RGBA").crop((dx,dy,dx+frame.width,dy+frame.height))
                    for image in (frame,decoded):
                        self.assertEqual(image.crop(box).tobytes(),rig.face.tobytes())
            self.assertGreater(len(origins),1)

    def test_face_bounds_and_legacy_rig(self):
        spec = json.loads(self.path.read_text())
        spec["idle"].pop("face_box")
        self.path.write_text(json.dumps(spec))
        rig = Idle(self.path)
        self.assertIsNone(rig.face_box)
        self.assertIsNotNone(rig.raster(rig.solve(0)).getbbox())
        for box in ([-1,0,5,6], [0,0,10,10], [70,42,70,44]):
            spec["idle"]["face_box"] = box
            self.path.write_text(json.dumps(spec))
            with self.assertRaisesRegex(ValueError,"face_box"):
                Idle(self.path)

    def test_invalid_amount_and_tick(self):
        with self.assertRaises(ValueError):
            Idle(self.path, float("nan"))
        with self.assertRaises(ValueError):
            export(self.path, self.root/"bad", tick=55)

    def test_small_rig_motion_and_sampling(self):
        short = Idle(self.path)
        tall = Idle(example(self.root/"tall", True))
        self.assertEqual((short.samples, tall.samples), (12, 4))
        self.assertAlmostEqual(tall.lift, .74*tall.unit)
        self.assertGreater(short.lift, .74*short.unit)
        self.assertLess(short.lift, tall.lift)
        spec = json.loads(self.path.read_text())
        spec['idle'].update(samples=4, lift_px=.74*short.unit)
        self.path.write_text(json.dumps(spec))
        original = Idle(self.path)

        def peak_change(rig):
            crops = []
            for frame in range(N):
                head = rig.raster(rig.solve(frame)).crop((44,24,86,52))
                bg = Image.new("RGB",head.size,"#9db3be")
                bg.paste(head,mask=head.getchannel("A"))
                crops.append(bg)
            return max(sum(ImageStat.Stat(ImageChops.difference(a,b)).mean)
                       for a,b in zip(crops, crops[1:]+crops[:1]))
        self.assertLess(peak_change(short), .8*peak_change(original))

    def test_bad_sampling_options(self):
        spec = json.loads(self.path.read_text())
        for samples, lift in [(0, .5), (12, -1)]:
            spec['idle'].update(samples=samples, lift_px=lift)
            self.path.write_text(json.dumps(spec))
            with self.assertRaises(ValueError):
                Idle(self.path)
