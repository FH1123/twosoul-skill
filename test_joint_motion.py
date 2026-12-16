import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent/"skills/fh-pixel-motion/scripts"))
from joint_motion import review, sample


class JointMotionTests(unittest.TestCase):
    def flags(self, angles, loop=False, times=None):
        return review([{"knee":a} for a in angles], times or [30]*len(angles),loop)["review"]

    def test_leg_chain(self):
        pose = sample({"hip":[1,0],"k":[2,1],"a":[1,2],"toe":[2,2]},
                      {"knee":["hip","k","a"],"ankle":["k","a","toe"]})
        self.assertEqual(pose, {"knee":90,"ankle":-135})

    def test_hold_and_abrupt_change(self):
        self.assertEqual(self.flags([0,0,0,0]),[])
        jump = self.flags([0,0,18,0])
        self.assertEqual([f["kind"] for f in jump],["hold_then_jump","reversal"])
        self.assertEqual(jump[1]["frames"],[2,3,4])

    def test_timed_steps_and_wrap(self):
        self.assertEqual(self.flags([0,6,18,24], times=[20,40,20,30]),[])
        self.assertEqual(self.flags([175,179,-177,-173]),[])
        self.assertEqual(self.flags([12,8,5,3,2,2,2]),[])

    def test_loop_finds_seam(self):
        self.assertFalse(self.flags([0,5,10,15]))
        self.assertEqual(self.flags([0,5,10,15],True)[0]["frames"],[4,1,2])

    def test_wrong_side(self):
        with self.assertRaisesRegex(ValueError, "Frame 2: wrist direction"):
            review([{"wrist":d} for d in [15,-15,15]],[30]*3,False,{"wrist":[0,20]})

    def test_invalid_evidence(self):
        with self.assertRaises(ValueError):
            self.flags([1,2,3], times=[30,0,30])
        with self.assertRaises(ValueError):
            sample({"e":[0,0],"w":[1,1],"p":[1,1]}, {"wrist":["e","w","p"]})
        with self.assertRaises(ValueError):
            review([{"k":1},{"k":2},{"a":5}],[30]*3,False)
