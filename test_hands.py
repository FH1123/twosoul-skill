"""Check wrist shape, attachment and separation independently of the rest stance."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent/"skills/fh-pixel-motion/scripts"))
from idle import Idle
from hands import check_hands, select_hands
from idle_demo import example
from rig import checked_pose, read_rig
from sheets import unpack


class HandTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = example(self.root/"character")
        self.data = json.loads(self.path.read_text())
        self.data["structure"] = {"joints":{"handN":[3,1]}}
        self.data["hands"] = {"handN":dict(style="closed",palm=[57,77],max_bend=35,
                    variants={"open":dict(file="open.png",palm=[57,78],max_bend=40)})}
        self.data["idle"]["hand_styles"] = {"handN":"open"}
        self.data["tests"]["reach"]["hand_styles"] = {"handN":"open"}
        self.art = Image.new("RGBA",(112,112))
        self.art.paste("red",(54,73,59,81))
        self.art.save(self.path.parent/"open.png")
        self.save()

    def save(self):
        self.path.write_text(json.dumps(self.data))

    def test_swaps_keep_wrist_and_rest(self):
        data,_,parts = read_rig(self.path)
        log = {}
        before,p = checked_pose(data,parts,"rest",log)
        checked_pose(data,parts,"reach",log)
        self.assertEqual(log["reach"]["hands"]["handN"]["style"],"open")
        after,q = checked_pose(data,parts,"rest",log)
        self.assertEqual((before.tobytes(),p),(after.tobytes(),q))
        rig = Idle(self.path)
        self.assertEqual(rig.stand.tobytes(),before.tobytes())
        self.assertEqual(rig.parts["handN"]["image"].tobytes(),self.art.tobytes())
        self.assertEqual(len(rig.cycle()[0]),48)

    def test_connected_but_bent_wrist(self):
        data,_,parts = read_rig(self.path)
        data["tests"]["reach"]["angles"]["handN"]=85
        with self.assertRaisesRegex(ValueError,"reach.*wrist bend"):
            checked_pose(data,parts,"reach",{})

    def test_signed_direction_and_variant(self):
        cfg = self.data["hands"]["handN"]
        cfg["bend_range"] = [-5,30]
        cfg["variants"]["open"]["bend_range"] = [-35,5]
        self.save()
        _,_,parts = read_rig(self.path)
        def turn(nodes, target):
            import math
            x,y = nodes["handN"]["pivot"]
            a,b = nodes["elbowN"]["pivot"]
            u,v = nodes["handN"]["_hand"]["palm"]
            base = math.degrees(math.atan2(v-y,u-x)-math.atan2(y-b,x-a))
            return check_hands(nodes, {}, {}, "test", {"handN":target-base})["handN"]
        self.assertEqual(turn(parts,20)["signed_deg"],20)
        with self.assertRaisesRegex(ValueError,"wrist direction"):
            turn(parts,-20)
        self.assertEqual(turn(select_hands(parts,{"handN":"open"}),-20)["signed_deg"],-20)

    def test_invalid_direction_range(self):
        self.data["hands"]["handN"]["bend_range"] = [25,-20]
        self.save()
        with self.assertRaisesRegex(ValueError,"bend_range"):
            read_rig(self.path)

    def test_one_bad_frame(self):
        rig = Idle(self.path)
        solve = rig.solve
        def altered(k):
            t = solve(k)
            if k == 9:
                x,y,a,scale=t["handN"]
                t["handN"]=x,y,a+1.4,scale
            return t
        rig.solve = altered
        with self.assertRaisesRegex(ValueError,"Frame 10.*wrist bend"):
            rig.cycle()

    def test_transient_contact(self):
        self.data["hands"]["handN"]["clear_of"]=["pack"]
        self.save()
        rig = Idle(self.path)
        solve = rig.solve
        def altered(k):
            state = solve(k)
            if k == 18:
                x,y = state["handN"][:2]
                state["pack"] = (x+6,y,0,(1,1))
            return state
        rig.solve = altered
        with self.assertRaisesRegex(ValueError,"Frame 19.*handN touches pack"):
            rig.cycle()

    def test_missing_or_duplicate_variant(self):
        self.data["idle"]["hand_styles"]["handN"]="unknown"
        self.save()
        with self.assertRaisesRegex(ValueError,"Unknown hand style"):
            Idle(self.path)
        self.data["hands"]["handN"]["variants"]["open"].update(file="handN.png",palm=[57,77])
        self.save()
        with self.assertRaisesRegex(ValueError,"duplicate hand art"):
            read_rig(self.path)

    def test_generated_cells(self):
        page=Image.new("RGBA",(100,32))
        page.paste("blue",(3,3,19,27))
        page.paste("red",(27,3,40,10))
        page.paste("gold",(55,4,61,10))
        page.paste("pink",(78,4,86,10))
        page.save(self.root/"sheet.png")
        cfg=dict(canvas=[64,64],version="art",view="side",facing="right",
            sheets=[dict(file="sheet.png",grid=[4,1],cells=["body","arm","hand","palm"])],
            parts=[dict(id="body",parent=None,at=[15,16],pivot=[24,30]),
                   dict(id="arm",parent="body",at=[26,20],pivot=[28,23]),
                   dict(id="hand",parent="arm",at=[37,20],pivot=[38,23])],
            tests=dict(fold=dict(angles=dict(arm=25)),
                       reach=dict(angles=dict(arm=-25),hand_styles=dict(hand="open"))),
            structure=dict(joints=dict(hand=[3,1])),
            hands=dict(hand=dict(style="closed",palm=[40,23],max_bend=25,
                  variants=dict(open=dict(id="palm",at=[37,20],palm=[41,23],max_bend=25)))))
        path=self.root/"layout.json"
        path.write_text(json.dumps(cfg))
        unpack(path,self.root/"out")
        result=json.loads((self.root/"out/check/joints.json").read_text())
        self.assertEqual(result["structure"]["reach"]["hands"]["hand"]["style"],"open")
