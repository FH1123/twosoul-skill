from pathlib import Path
import sys
import unittest
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent / "skills/pixel-motion/scripts"))
from layer_review import inspect_layers


def mask(box):
    im = Image.new("L", (18,18))
    im.paste(255,box)
    return im


class LocalLayerTest(unittest.TestCase):
    def setUp(self):
        self.layers = {"shin": mask((6,2,10,12)), "boot": mask((6,10,15,16)),
                       "coat": mask((3,1,13,14))}
        self.joint = ("shin", "boot", (5,9,11,14), 4)

    def test_hidden_break(self):
        self.layers["boot"] = mask((6,13,15,16))
        report = inspect_layers(14,self.layers,[self.joint])
        self.assertEqual(report["failed"][0]["pixels"],0)
        self.assertEqual(report["frame_1based"],14)

    def test_other_overlap_cannot_hide_a_gap(self):
        self.layers["boot"].paste(0,(6,10,10,13))
        self.layers["boot"].paste(255,(6,3,10,7))
        self.assertEqual(len(inspect_layers(1,self.layers,[self.joint])["failed"]),1)

    def test_occlusion_is_not_a_break(self):
        report = inspect_layers(4,self.layers,[self.joint],[("coat","boot")])
        self.assertFalse(report["failed"])
        self.assertEqual(report["contacts"][0]["pixels"],8)
        self.assertEqual(report["review"][0]["box"],[6,10,13,14])

    def test_missing_layer_and_invalid_box(self):
        with self.assertRaises(ValueError):
            inspect_layers(1,self.layers,[],[("coat","missing")])
        with self.assertRaises(ValueError):
            inspect_layers(1,self.layers,[("shin","boot",(-1,0,10,10),1)])

    def test_rgba_and_alpha_threshold(self):
        im = Image.new("RGBA",(18,18),"red")
        im.putalpha(self.layers["boot"].point(lambda v: min(127,v)))
        self.layers["boot"]=im
        self.assertTrue(inspect_layers(1,self.layers,[self.joint])["failed"])
