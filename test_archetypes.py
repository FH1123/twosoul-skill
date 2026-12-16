"""Project-level regression for v1 motion drafts, independent of the legacy runner."""
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0,str(Path(__file__).resolve().parent/"skills/fh-pixel-motion/scripts"))
from archetypes import load_archetype, compile_locomotion, extract_rig_metrics, validate
from locomotion import generate

FOLDER = ROOT/"Art/Previews/PixelMotion-Internal/blueprint01/actor"
DRAFTS = ROOT/".pixel-motion/draft_archetypes"


@unittest.skipUnless(FOLDER.is_dir() and DRAFTS.is_dir(),"needs project fixtures")
class DraftTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rig = json.loads((FOLDER/"actor.json").read_text(encoding="utf8"))
        cls.rig["art"] = {n:Image.open(FOLDER/(n+".png")).convert("RGBA") for n in cls.rig["order"]}
        cls.metrics = extract_rig_metrics(cls.rig,cls.rig["art"])

    def read(self, name="chase"):
        return load_archetype("draft:run_"+name,project_root=ROOT)

    def test_quantized_contacts(self):
        for name,n,stance in [("chase",12,4),("qinggong",14,2),("low_dash",10,4),("stroll",18,10)]:
            cycle = compile_locomotion(self.read(name),self.metrics)
            self.assertEqual((cycle.count,cycle.stance),(n,stance))
            counts = [sum(f.planted for f in cycle.solve(i)[1]) for i in range(n)]
            self.assertEqual(counts.count(2),max(0,stance*2-n))
            self.assertEqual(counts.count(0),max(0,n-stance*2))
            actor = generate(self.rig,cycle)
            for i in cycle.signatures:
                self.assertEqual(actor.frame(i)[0].tobytes(),actor.frame(i+n)[0].tobytes())

    def test_swing_does_not_warp_contacts(self):
        src = self.read()
        a = compile_locomotion(src,self.metrics)
        src["timing"]["swing_curve"] = "linear"
        b = compile_locomotion(src,self.metrics)
        for i in range(a.stance):
            self.assertEqual(a.foot(i,0),b.foot(i,0))
        self.assertNotEqual(a.foot(a.stance,0),b.foot(b.stance,0))

    def test_arm_modes(self):
        for name in ["low_dash","qinggong"]:
            cycle = compile_locomotion(self.read(name),self.metrics)
            for i in range(cycle.count):
                state = generate(self.rig,cycle).frame(i)[2]
                for side,chain in enumerate(self.rig["arms"]):
                    back = state[chain[2]][0][0]<state[chain[0]][0][0]
                    self.assertEqual(back,name=="low_dash" or side==1)

    def test_collision_and_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            formal = Path(tmp)/"archetypes/locomotion"
            formal.mkdir(parents=True)
            path = formal/"run_chase.json"
            path.write_text(json.dumps(self.read()),encoding="utf8")
            with self.assertRaises(ValueError):
                load_archetype("formal:run_chase",skill_root=tmp)
            path.write_text(json.dumps(dict(self.read(),scope="formal")),encoding="utf8")
            with self.assertRaises(ValueError):
                load_archetype("run_chase",skill_root=tmp,project_root=ROOT)
            self.assertEqual(load_archetype("formal:run_chase",skill_root=tmp)["scope"],"formal")
        for ref in ["../something","draft:../../run_chase","bad:run_chase"]:
            with self.assertRaises(ValueError):
                load_archetype(ref,project_root=ROOT)

    def test_invalid_drafts(self):
        src = self.read()
        for key in src["key_poses"]:
            key["signature"] = False
        with self.assertRaises(ValueError):
            validate(src)
        for field,value in [("phase",.5),("phase",.41),("phase",math.nan)]:
            src = self.read()
            src["key_poses"][0][field] = value
            with self.assertRaises(ValueError):
                validate(src)
        src = self.read()
        src["key_poses"][0]["lead_leg"]["foot_y"] = .1
        with self.assertRaises(ValueError):
            validate(src)
        with self.assertRaises(ValueError):
            compile_locomotion(self.read(),self.metrics,overrides={"unknown":0})
