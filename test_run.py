"""Run with python -B test_run.py from an unpacked release."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from PIL import Image, ImageChops

SCRIPT = Path(__file__).resolve().parent/'skills'/'fh-pixel-motion'/'scripts'/'run.py'


class RunTests(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)

    def render(self, name, *args, ok=True):
        dest = self.root/name
        result = subprocess.run([sys.executable,'-B',str(SCRIPT),'--out',str(dest),*args],
                                cwd=self.root,capture_output=True,text=True,encoding='utf8')
        self.assertEqual(result.returncode,0 if ok else 2,result.stderr)
        return dest

    def test_wind(self):
        a = self.render('low','--wind','1')
        b = self.render('high','--from-wind','1','--wind','9')
        info = [json.loads((folder/'run.json').read_text()) for folder in (a,b)]
        self.assertEqual(info[0]['body_sha256'],info[1]['body_sha256'])
        self.assertEqual(info[1]['contact_frames'],[0,1,2,3,4,8,9,10,11,12])
        for folder in (a,b):
            with Image.open(folder/'run.png') as atlas:
                self.assertEqual(atlas.size,(448,352))
                self.assertEqual(atlas.mode,'RGBA')
                unique = set()
                for i in range(16):
                    x,y = (i%4)*112,(i//4)*88
                    with Image.open(folder/'frames'/f'{i:02}.png') as frame:
                        self.assertEqual(frame.size,(112,88))
                        self.assertEqual(frame.tobytes(),atlas.crop((x,y,x+112,y+88)).tobytes())
                        self.assertEqual(frame.getbbox()[3]==80,i in info[1]['contact_frames'])
                        self.assertEqual(frame.getchannel('A').getextrema(),(0,255))
                        unique.add(frame.tobytes())
                self.assertEqual(len(unique),16)
        with Image.open(a/'run.png') as first, Image.open(b/'run.png') as last:
            for i in range(16):
                x,y = (i%4)*112,(i//4)*88
                diff = ImageChops.difference(first,last).crop((x,y,x+112,y+88))
                rect = diff.getbbox(alpha_only=False)
                self.assertIsNotNone(rect)
                self.assertLessEqual(rect[2],56)
                self.assertLess(rect[3],60)
        for gif in (a/'run.gif',b/'run.gif',b/'compare.gif'):
            with Image.open(gif) as im:
                self.assertEqual(im.n_frames,16)
                self.assertEqual(im.info['loop'],0)
                self.assertEqual(im.size,(480,270))
                for i in range(16):
                    im.seek(i)
                    im.load()
                    self.assertEqual(im.info['duration'],40)

    def test_options(self):
        a = self.render('a','--wind','0','--hat','honey','--scarf','iris')
        b = self.render('b','--wind','0','--hat','honey','--scarf','iris','--tick-ms','80')
        self.assertEqual((a/'run.png').read_bytes(),(b/'run.png').read_bytes())
        with Image.open(b/'run.gif') as gif:
            self.assertEqual(gif.info['duration'],80)
        with Image.open(a/'frames'/'00.png') as frame:
            frame.crop((51,7,89,31)).save(self.root/'test.png')
        c = self.render('c','--head','test.png','--wind','10')
        self.assertTrue((c/'head.png').exists())
        self.render('c',ok=False)
        self.render('invalid','--wind','11',ok=False)
        self.render('badhead','--head','a/run.png',ok=False)
        self.render('identical','--wind','3','--from-wind','3',ok=False)


if __name__ == '__main__':
    unittest.main()
