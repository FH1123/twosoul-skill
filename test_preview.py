"""Integration checks for the player camera and custom transparent frames."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).parent / "skills/fh-pixel-motion/scripts"))
from preview import layout, read_frames, repeat_loops, save_gif, save_webp


class SceneTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.bg = self.root/"level.png"
        Image.new("RGB",(640,360),"#244562").save(self.bg)
        self.sprite = Image.new("RGBA",(188,228))
        ImageDraw.Draw(self.sprite).rectangle((7,4,182,222),"#ffdd00")

    def test_large_character_and_equipment_fit_without_resampling(self):
        cycles = [[self.sprite]]*2
        bg, origins = layout(cycles,(94,223))
        self.assertEqual(9*bg.width,16*bg.height)
        self.assertGreaterEqual(bg.height,219*3)
        self.assertEqual(origins[0][1],origins[1][1])
        self.assertGreater(origins[1][0]-origins[0][0],188)
        for x,y in origins:
            self.assertTrue(0 < x < bg.width-188)
            self.assertTrue(0 < y < bg.height-228)

    def test_project_ground_and_airborne_frames(self):
        lifted = Image.new("RGBA",self.sprite.size)
        lifted.paste(self.sprite,(0,-2))
        clip = self.root/"clip.gif"
        save_gif(clip,[[self.sprite,lifted]]*2,60,(94,223),background=self.bg,ground_y=307)
        with Image.open(clip) as im:
            self.assertEqual(im.size,(640,360))
            for frame in (0,1):
                im.seek(frame)
                self.assertEqual(im.info["duration"],60)
                scene = im.convert("RGB")
                for x in (160,480):
                    y = 307-2*frame
                    self.assertEqual(scene.getpixel((x,y-1)),(255,221,0))
                    self.assertEqual(scene.getpixel((x,y)),(36,69,98))
                    self.assertEqual(scene.getpixel((x-88,y-1)),(36,69,98))

    def test_no_truncation_or_clipping(self):
        with self.assertRaisesRegex(ValueError,"equal length"):
            layout([[self.sprite],[self.sprite]*2],(94,223))
        with self.assertRaisesRegex(ValueError,"Clipped"):
            layout([[self.sprite]],(94,223),self.bg,40)
        with self.assertRaisesRegex(ValueError,"pivot"):
            layout([[self.sprite]],(999,230))
        with self.assertRaisesRegex(ValueError,"ground-y"):
            layout([[self.sprite]],(94,223),self.bg)

    def test_three_choices_keep_scale_spacing_and_cadence(self):
        cycles = []
        for n in (2,3,4):
            cycle = []
            for j in range(n):
                im = self.sprite.copy()
                im.putpixel((94,222),(80+j,20*n,40,255))
                cycle.append(im)
            cycles.append(cycle)
        synced = repeat_loops(cycles)
        path = self.root/"choose.webp"
        save_webp(path,synced,60,(94,223),self.bg,264)
        with Image.open(path) as scene:
            self.assertEqual(scene.n_frames,12)
            elapsed = 0
            for i in range(12):
                scene.seek(i)
                scene.load()
                elapsed += scene.info["duration"]
                self.assertEqual(elapsed,round((i+1)*1000/60))
                for x,n in zip((106,320,533),(2,3,4)):
                    self.assertEqual(scene.getpixel((x,263))[:3],(80+i%n,20*n,40))
                    self.assertEqual(scene.getpixel((x,264))[:3],(36,69,98))
                    self.assertEqual(scene.getpixel((x-87,263))[:3],(255,221,0))

    def test_three_labels_and_camera_fit(self):
        wide = Image.new("RGBA",(340,64),"#eecc00")
        bg,origins = layout([[wide]]*3,(170,64))
        self.assertGreater(origins[0][0],0)
        self.assertLess(origins[2][0]+340,bg.width)
        self.assertGreater(origins[1][0]-origins[0][0],340)
        for x,y in origins:
            badge = bg.crop((x+145,bg.height*8//9,x+195,bg.height))
            self.assertIn((255,223,152),{c for _,c in badge.getcolors(4096)})
        with self.assertRaisesRegex(ValueError,"Clipped"):
            layout([[wide]]*3,(170,64),self.bg,264)
        with self.assertRaises(ValueError):
            layout([[wide]]*4,(170,64))

    def test_only_repeat_whole_cycles_on_request(self):
        self.assertEqual([len(s) for s in repeat_loops([list(range(n)) for n in (28,24,28)])],[168]*3)
        with self.assertRaisesRegex(ValueError,"600"):
            repeat_loops([[1]*29,[2]*31,[3]*33])
        with self.assertRaisesRegex(ValueError,"nonempty"):
            repeat_loops([[1],[]])

    def test_numbered_frames(self):
        frames = self.root/"frames"
        frames.mkdir()
        self.sprite.save(frames/"10.png")
        self.sprite.save(frames/"8.png")
        with self.assertRaisesRegex(ValueError,"consecutively"):
            read_frames(frames)
        self.sprite.save(frames/"9.png")
        self.assertEqual(len(read_frames(frames)),3)
