"""Region review must catch local faults despite moving decorations."""
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent / "skills/fh-pixel-motion/scripts"))
from islands import inspect_frame
from regions import inspect, head_cadence


class HeadCadenceTest(unittest.TestCase):
    @staticmethod
    def samples(levels):
        return [Image.new("RGBa", (6,6), (v,v,v,255)) for v in levels]

    def test_small_palette_changes_do_not_mask_long_hold(self):
        head = self.samples([30,31,30,31,30,80])
        shoulder = self.samples([10,16,22,28,34,40])
        found = head_cadence(head, shoulder, [50]*6, False, 250)["review"]
        self.assertEqual([(e["first"],e["last"],e["exit_frame"],e["ms"]) for e in found],
                         [(1,5,6,250)])
        self.assertFalse(head_cadence(head, head, [50]*6, False, 250)["review"])
        self.assertFalse(head_cadence(head, shoulder, [40]*6, False, 250)["review"])

    def test_hold_across_loop_with_mixed_delays(self):
        head = self.samples([20,20,70,20,20,20])
        shoulder = self.samples([10,16,22,28,34,40])
        delays = [50,60,50,40,60,50]
        found = head_cadence(head, shoulder, delays, True, 250)["review"]
        self.assertEqual([(e["first"],e["last"],e["exit_frame"],e["ms"]) for e in found],
                         [(4,2,3,260)])
        self.assertFalse(head_cadence(head, shoulder, delays, False, 250)["review"])

    def test_continuous_head_or_static_body(self):
        smooth = self.samples(range(0,80,10))
        still = self.samples([10]*8)
        for a,b in [(smooth,smooth),(still,smooth),(smooth,still)]:
            self.assertFalse(head_cadence(a,b,[50]*8,True,250)["review"])


class RegionsTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for i in range(6):
            im = Image.new("RGBA", (10, 12))
            im.paste((80+i%2, 50, 20, 255), (2, 1, 8, 11))
            im.putpixel((i+2, 0), (220, 20, 15, 255))
            if i in (2, 3):
                im.putpixel((4, 5), (0, 0, 0, 0))
            self.assertEqual(inspect_frame(im), [])
            im.resize((20, 24), Image.Resampling.NEAREST).save(self.root / f"{i}.png")

    def test_hole_and_static_region_despite_motion(self):
        result = inspect(self.root, {"arm": (3, 4, 6, 7), "legs": (1, 8, 9, 12),
                                     "hair": (2, 0, 8, 1)}, scale=2, tick=70)["regions"]
        self.assertTrue(result["legs"]["static"])
        self.assertFalse(result["hair"]["static"])
        self.assertEqual(result["arm"]["newly_clear_vs_first"],
                         [{"frame": 3, "pixels": 1}, {"frame": 4, "pixels": 1}])
        self.assertEqual(result["arm"]["longest_hold"]["ms"], 140)

    def test_loop_hold(self):
        result = inspect(self.root, {"x": (4, 5, 5, 6)}, scale=2, loop=True)
        self.assertEqual(result["regions"]["x"]["longest_hold"],
                         {"first": 5, "last": 2, "frames": 4, "ms": None})

    def test_invalid_boxes_and_scale(self):
        for box, scale in [((1, 2, 11, 3), 2), ((1, 2, 1, 2), 2), ((0, 0, 2, 2), 3)]:
            with self.assertRaises(ValueError):
                inspect(self.root, {"x": box}, scale=scale)

    def test_first_frame_gap_and_open_edge(self):
        for i in range(6):
            im = Image.new("RGBA",(7,7),"white")
            im.putpixel((3,3),(0,0,0,0))
            im.putpixel((0,0),(0,0,0,0))
            im.save(self.root/f"{i}.png")
        result = inspect(self.root, {"joint":(0,0,7,7)}, tick=50)
        region = result["regions"]["joint"]
        self.assertEqual(region["newly_clear_vs_first"], [])
        self.assertEqual(region["enclosed_clear"], [{"frame":i+1,"pixels":1} for i in range(6)])

    def test_sampled_background_and_loop_hold_exit(self):
        for i in range(6):
            im = Image.new("RGB",(7,7),"white")
            if i != 2:
                im.putpixel((3,3),(53,111,125))
            im.save(self.root/f"{i}.png")
        result = inspect(self.root, {"joint":(0,0,7,7)}, tick=50, loop=True, bg=[[53,111,125]])
        self.assertFalse(result["has_transparency"])
        region = result["regions"]["joint"]
        self.assertEqual(len(region["enclosed_clear"]),5)
        self.assertEqual(region["review_holds"],[dict(first=4,last=2,frames=5,ms=250,exit_pixels=1)])
        self.assertEqual(region["largest_step"],dict(first=2,last=3,pixels=1))
        self.assertEqual(region["loop_step"]["pixels"],0)

    def test_webp_variable_timing_and_loop_step(self):
        frames = [Image.new("RGB",(5,5),c) for c in ("orange","green","blue")]
        webp = self.root/"clip.webp"
        frames[0].save(webp,save_all=True,append_images=frames[1:],duration=[35,265,45],lossless=True)
        r = inspect(webp, {"head":(0,0,5,5)},loop=True)["regions"]["head"]
        self.assertEqual(r["review_holds"],[dict(first=2,last=2,frames=1,ms=265,exit_pixels=25)])
        self.assertEqual(r["loop_step"], dict(first=3,last=1,pixels=25))

    def test_one_local_jump_in_otherwise_moving_region(self):
        for i in range(6):
            im = Image.new("RGB",(7,7),"white" if i < 3 else "black")
            im.putpixel((0,0),(255, 0, i*15))
            im.save(self.root/f"{i}.png")
        result = inspect(self.root, {"head":(0,0,7,7)}, tick=50)
        self.assertEqual(result["total_ms"],300)
        self.assertEqual(result["regions"]["head"]["review_spikes"],
                         [dict(first=3,last=4,pixels=49,relative_rate=49)])

    def test_tolerance_and_gif_delays(self):
        frames = [Image.new("RGB", (4, 4), (i, 20, 30)) for i in (40, 41, 42, 43)]
        gif = self.root / "test.gif"
        frames[0].save(gif, save_all=True, append_images=frames[1:], duration=[50, 60, 80, 100])
        result = inspect(gif, {"x": (0, 0, 2, 2)})["regions"]["x"]
        self.assertFalse(result["static"])
        self.assertEqual(result["longest_hold"]["ms"], 190)
