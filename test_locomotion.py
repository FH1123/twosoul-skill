"""Run invariants with synthetic chains, unrelated names, boot shapes and sizes."""
import math
from pathlib import Path
import sys
import unittest
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).parent / "skills/fh-pixel-motion/scripts"))
sys.path.insert(0, str(Path(__file__).parent / "qa"))
from legacy_stride import running_leg
from locomotion import (Run, RunCycle, BipedRun, bind_legs, periodic_lag, render_layer,
                        support_check, Foot, pose_body, body_channels)


def sample(scale=1, heel=23, drop=.02):
    pivots, art, chains = {}, {}, []
    for suffix, width in (("L",9),("R",12)):
        a,b,c = [name+suffix for name in ("A","B","C")]
        chains.append([a,b,c])
        pivots[a],pivots[b],pivots[c] = (5,0),(5,28*scale),(5,52*scale)
        im = Image.new("RGBA",(42,128))
        ImageDraw.Draw(im).rectangle((2,49*scale,5+int(width*scale),62*scale-1),"white")
        art[c] = im
    legs = bind_legs(pivots,art,chains,(-2*scale,2*scale))
    return RunCycle(legs,Run(1.3,10/3,1/3,heel,.39,.1,drop,6,45,.07),20,(120,200))


class GroundTest(unittest.TestCase):
    def test_data_only_binding(self):
        for scale in (.5,1,1.5):
            cycle = sample(scale)
            pivots,art = {"base":(5,5)},{"base":Image.new("RGBA",(11,11),"white")}
            for leg in cycle.legs:
                a,b,c = leg.ids
                pivots[a],pivots[b],pivots[c] = (5,0),(5,leg.upper),leg.pivot
                art[a] = art[b] = art["base"]
                art[c] = leg.shoe
            cfg = dict(links=[dict(id="base",gains={"lean":1})],
                       chains=[leg.ids for leg in cycle.legs],
                       stance=[leg.hip_x for leg in cycle.legs],
                       order=list(art),pelvis_offset=[0,0])
            actor = BipedRun(pivots,art,cfg,cycle.profile,20,cycle.origin,(240,220))
            for i in range(cycle.count):
                frame,layers,poses,feet,_ = actor.frame(i)
                self.assertEqual(frame.tobytes(),actor.frame(i+cycle.count)[0].tobytes())
                self.assertLessEqual(frame.getbbox()[3],200)
                self.assertEqual(set(layers),set(art))

    def test_pose(self):
        for scale in (.5,1,1.5):
            cycle = sample(scale)
            feet = [None,None]
            for i in range(cycle.count):
                joints, targets, delta = cycle.solve(i)
                self.assertEqual(cycle.solve(i+cycle.count),cycle.solve(i))
                for side,(leg,foot,(a,b,c)) in enumerate(zip(cycle.legs,targets,joints)):
                    self.assertAlmostEqual(math.dist(a,b),leg.upper)
                    self.assertAlmostEqual(math.dist(b,c),leg.lower)
                    im = render_layer(leg.shoe,leg.pivot,c,math.radians(foot.pitch),(240,220))
                    report = support_check(leg,foot,im,200,i*cycle.travel,feet[side])
                    if foot.planted and feet[side] is None:
                        feet[side] = report
            self.assertTrue(all(feet))

    def test_height_does_not_move_feet(self):
        a,b = sample(),sample(drop=.08)
        self.assertNotEqual(a.solve(1)[0],b.solve(1)[0])
        for i in range(a.count):
            self.assertEqual(a.solve(i)[1],b.solve(i)[1])
        self.assertLess(a.solve(0,height=500)[2],0)
        with self.assertRaises(ValueError):
            a.solve(0,feet=[Foot((5000,100),0,True)]*2)

    def test_contact_failures(self):
        cycle = sample()
        leg = cycle.legs[0]
        foot = cycle.foot(1,0)
        def moved(dx,dy):
            point = foot.ankle[0]+dx,foot.ankle[1]+dy
            return render_layer(leg.shoe,leg.pivot,point,0,(240,220))
        ref = support_check(leg,foot,moved(0,0),200,0)
        for x,y in [(0,1),(0,-1),(3,0)]:
            with self.assertRaises(ValueError):
                support_check(leg,foot,moved(x,y),200,0,ref)
        with self.assertRaises(ValueError):
            support_check(leg,foot,moved(0,0),200,3,ref)

    def test_body_channels_and_seam(self):
        cycle = sample()
        waves = body_channels(cycle)
        decay = math.exp(-1/(cycle.profile.lag_seconds*cycle.fps))
        self.assertAlmostEqual(waves[0]["trail"],decay*waves[-1]["trail"]+
                               (1-decay)*waves[0]["compression"])
        for v in periodic_lag([1]*12,.11,20):
            self.assertAlmostEqual(v,1)
        for names in [("root","arm"),("base","link")]:
            a,b = names
            links = [dict(id=a),dict(id=b,parent=a,gains={"swing":1})]
            t = pose_body({a:(0,0),b:(3,0)},links,(1,2),waves[0],{})
            self.assertEqual(t[b][0],(4,2))
            self.assertAlmostEqual(math.degrees(t[b][1]),waves[0]["swing"])


class RunningLegTest(unittest.TestCase):
    def test_stride(self):
        for scale in (.5, 1, 1.5):
            stride = 12 * scale
            for side in (0, 1):
                def sample(i):
                    return running_leg(i, side, (100, 150), 29*scale, 24*scale,
                                       10*scale, stride, scale)
                stance = []
                for i in range(12):
                    leg = sample(i)
                    self.assertEqual(sample(i+12), leg)
                    self.assertAlmostEqual(math.dist(leg.hip, leg.knee), 29*scale)
                    self.assertAlmostEqual(math.dist(leg.knee, leg.ankle), 24*scale)
                    if leg.planted:
                        self.assertEqual(leg.pitch, 0)
                        self.assertEqual(leg.ankle[1], 150-10*scale)
                        stance.append((i, leg.ankle[0]+i*stride))
                self.assertEqual([i for i, _ in stance], list(range(6*side, 6*side+4)))
                self.assertEqual(len({x for _, x in stance}), 1)

    def test_reject_invalid_geometry(self):
        for side, scale in ((2, 1), (0, 0)):
            with self.assertRaises(ValueError):
                running_leg(1, side, (0, 0), 29, 24, 10, 12, scale)
