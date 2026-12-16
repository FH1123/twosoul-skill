"""Verify the offline player's independent visual and audio channels."""
import base64
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
import wave

from PIL import Image

sys.path.insert(0,str(Path(__file__).parent/'skills'/'fh-pixel-motion'/'scripts'))
from player import write_player


def decode(uri):
    return io.BytesIO(base64.b64decode(uri.split(',',1)[1]))


def payload(path):
    page=path.read_text(encoding='utf8')
    return json.loads(page.split('id="data">',1)[1].split('</script>',1)[0])


class PlayerTest(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out=Path(temp.name)/'preview.html'
        self.scenes=[Image.new('RGB',(11,7),'black') for _ in range(3)]
        self.scenes[1].putpixel((2,2),(0,0,8))
        self.scenes[2].putpixel((4,3),(1,0,0))

    def test_same_frame_toggle(self):
        effects=[s.copy() for s in self.scenes]
        effects[1].putpixel((9,5),(11,22,33))
        effects[1].putpixel((0,0),(0,175,0))
        write_player(self.out,'jump',self.scenes,40,effects=effects,shake=[0,2,-1])
        data=payload(self.out)
        self.assertEqual(data['offsets'],[0,2,-1])
        for i in range(3):
            canvas=Image.open(decode(data['bg'])).convert('RGB')
            for channel,want in [('frames',self.scenes),('fx',effects)]:
                patch=data[channel][i]
                if patch:
                    tile=Image.open(decode(patch[2]))
                    canvas.paste(tile,tuple(patch[:2]),tile)
                self.assertEqual(canvas.tobytes(),want[i].tobytes())

    def test_audio_loop_length(self):
        track=self.out.with_suffix('.wav')
        with wave.open(str(track),'wb') as stream:
            stream.setparams((1,2,8000,0,'NONE','NONE'))
            stream.writeframes(b'\x01\x00'*800)
        write_player(self.out,'audio',self.scenes,40,audio=track)
        with wave.open(decode(payload(self.out)['sound'])) as stream:
            self.assertEqual(stream.getnframes(),960)
            self.assertEqual(stream.readframes(960),b'\x01\x00'*800+b'\0'*320)
        with self.assertRaises(ValueError):
            write_player(self.out,'too long',self.scenes,20,audio=track)

    def test_plain_preview(self):
        title='</script> & 星'
        write_player(self.out,title,self.scenes,40)
        data=payload(self.out)
        self.assertEqual(data['title'],title)
        self.assertEqual((data['fx'],data['offsets'],data['sound']),([],[],None))
        with self.assertRaises(FileExistsError):
            write_player(self.out,title,self.scenes,40)

    def test_reject_mismatch(self):
        for options in [dict(effects=[]),dict(shake=[0,0]),dict(shake=[0,7,0]),
                        dict(effects=[Image.new('RGB',(5,5))]*3)]:
            with self.assertRaises(ValueError):
                write_player(self.out,'jump',self.scenes,40,**options)
        self.assertFalse(self.out.exists())
