from pathlib import Path
import sys
import unittest
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent / "skills/fh-pixel-motion/scripts"))
from layer_review import (inspect_layers, check_structure, guide_visibility, validate_landmarks,
                          appearance_review, bind_landmarks, visibility_changes, visible_samples)


def mask(box):
    im = Image.new("L", (18,18))
    im.paste(255,box)
    return im


class LocalLayerTest(unittest.TestCase):
    def test_unmarked_color_change_in_same_layer_and_silhouette(self):
        guide = Image.new("RGBA",(24,16),"#391e46")
        guide.paste("#e8b849",(9,3,13,7))
        rest = guide.copy()
        rest.paste("#c02746",(9,3,13,7))
        result = appearance_review(guide,rest)
        self.assertEqual((result["guide_only"],result["rest_only"]),(16,16))
        self.assertEqual(result["review"][0]["box"],[8,0,16,8])

    def test_unmarked_review_ignores_hidden_rgb_and_one_pixel_rounding(self):
        a = Image.new("RGBA",(18,18),(0,0,0,0))
        b = Image.new("RGBA",(18,18),(255,20,0,0))
        a.paste("red",(2,4,6,7))
        b.paste("red",(3,3,7,6))
        self.assertFalse(appearance_review(a,b)["review"])
        a.putpixel((0,0),(255,255,255,255))
        b.putpixel((17,0),(255,255,255,255))
        report = appearance_review(a,b)
        self.assertEqual((report["guide_only"],report["rest_only"]),(1,1))

    def test_auto_samples_cover_tiny_and_report_hidden_parts(self):
        layers = {"hidden":mask((1,1,3,3)), "body":mask((1,1,17,17)),
                  "pin":mask((5,5,6,6))}
        anchors,hidden = visible_samples(layers)
        self.assertEqual(hidden,["hidden"])
        self.assertEqual({a[1] for a in anchors},{"body","pin"})
        self.assertEqual(visibility_changes(layers,anchors,lambda k,p:p),[])
        layers["sleeve"] = mask((3,3,8,8))
        changes = visibility_changes(layers,anchors,lambda k,p:p)
        self.assertTrue(any(c["layer"]=="pin" and c["covered_by"]==["sleeve"] for c in changes))

    def test_one_bow_point_can_pass_while_front_clasp_is_covered(self):
        guide = Image.new("RGBA", (18,18))
        guide.putalpha(mask((1,2,17,14)))
        layers = {"tunic":mask((5,2,17,14)), "bow":mask((5,4,16,12))}
        rules = {"knot":{"layers":["bow"],"points":[[7,7]],"radius":0}}
        self.assertEqual(guide_visibility(guide, layers, rules)["failed"],[])
        rules.update(rear_loop={"layers":["bow"],"points":[[3,6]]},
                     clasp={"layers":["tunic"],"points":[[13,6],[13,10]],"radius":0})
        report = guide_visibility(guide,layers,rules)
        self.assertEqual(report["failed"],["rear_loop","clasp"])
        self.assertEqual(report["regions"]["clasp"]["misses"][0]["covered_by"],["bow"])
        layers["bow"] = mask((1,4,8,12))
        self.assertFalse(guide_visibility(guide,layers,rules)["failed"])

    def test_local_cover_follows_moving_layer_and_reports_frontmost(self):
        rest = {"hand":mask((2,3,8,9))}
        anchors = bind_landmarks(rest, {"fingers":{"layers":["hand"],"points":[[4,5]]}})
        moved = {"hand":mask((7,4,13,10))}
        def project(name,p):
            return p[0]+5,p[1]+1
        self.assertEqual(visibility_changes(moved, anchors, project), [])
        moved.update(ribbon=mask((8,5,11,8)), bow=mask((8,5,11,8)))
        issue, = visibility_changes(moved, anchors, project)
        self.assertEqual((issue["covered_by"],issue["at"]), (["bow"],[9,6]))
        moved["hand"] = mask((7,8,13,10))
        issue, = visibility_changes(moved, anchors, project)
        self.assertEqual(issue["reason"], "missing_material")
        self.assertFalse(issue["covered_by"])

    def test_landmark_near_boundary_uses_visible_rest_owner(self):
        layers = {"arm":mask((3,3,8,9)), "sleeve":mask((3,3,6,9))}
        rules = {"wrist":{"layers":["arm"],"points":[[5,5]]}}
        self.assertEqual(bind_landmarks(layers,rules)[0][2],(6,5))
        rules["wrist"]["radius"] = 0
        with self.assertRaisesRegex(ValueError, "no visible rest"):
            bind_landmarks(layers,rules)

    def test_same_silhouette_but_front_panel_hidden_by_leg(self):
        guide = Image.new("RGBA", (18,18))
        guide.putalpha(mask((2,2,16,16)))
        rules = {"hem":{"layers":["coat"],"points":[[9,9],[4,4]]}}
        layers = {"coat":mask((2,2,16,16)), "leg":mask((7,7,12,12))}
        report = guide_visibility(guide, layers, rules)
        self.assertEqual(report["missing_px"], 0)
        self.assertEqual(report["regions"]["hem"]["misses"],
                         [dict(point=[9,9], reason="occluded", covered_by=["leg"])])
        self.assertFalse(guide_visibility(guide, dict(reversed(list(layers.items()))), rules)["failed"])

    def test_displaced_panel_and_landmark_tolerance(self):
        guide = Image.new("RGBA", (18,18), "red")
        layers = {"panel": mask((6,2,15,14))}
        rules = {"edge":{"layers":["panel"], "points":[[4,6],[5,6]]}}
        report = guide_visibility(guide,layers,rules)
        self.assertGreater(report["missing_px"],0)
        self.assertEqual(report["regions"]["edge"]["misses"],
                         [dict(point=[4,6],reason="not_at_guide_position",covered_by=[])])

    def test_reject_bad_landmarks_before_artwork(self):
        guide = Image.new("RGBA", (18,18))
        for rules in ({}, {"x":{"layers":["cape"],"points":[[1,1]]}},
                      {"x":{"layers":["missing"],"points":[[1,1]]}}):
            with self.assertRaises(ValueError):
                validate_landmarks(guide, {"cape"}, rules)

    def test_touching_but_offset_knee(self):
        cfg = {"joints":{"shin":[4,3]}, "seams":{"shin":[2,5]}}
        nodes = {"shin":{"parent":"thigh"}}
        pivots = {"thigh":[9,2],"shin":[9,10]}
        layers = {"thigh":mask((4,1,11,12)), "shin":mask((6,9,16,17))}
        with self.assertRaisesRegex(ValueError,"shin seam mismatch.*3.5"):
            check_structure(cfg,nodes,layers,pivots,"stand")
        layers["thigh"] = mask((7,1,14,12))
        seam = check_structure(cfg,nodes,layers,pivots,"stand")["seams"]["shin"]
        self.assertEqual((seam["offset_px"],seam["shared_px"]),(.5,7))

    def test_horizontal_narrow_contact(self):
        cfg = {"joints":{"b":[3,1]}, "seams":{"b":[2,4]}}
        layers = {"a":mask((1,4,11,11)), "b":mask((9,6,17,9))}
        with self.assertRaisesRegex(ValueError,"seam mismatch.*axis.*y"):
            check_structure(cfg,{"b":{"parent":"a"}},layers,{"a":[2,7],"b":[9,7]},"test")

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
