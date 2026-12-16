"""Exercise the installed CLI from distinct processes in a portable project."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


SKILL = Path(__file__).resolve().parent / "skills" / "fh-pixel-motion"
CLI = SKILL / "scripts" / "motion_history.py"


class Handoff(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "玩家 一"
        self.root.mkdir()
        self.log = self.root / ".pixel-motion" / "history.jsonl"
        shutil.copyfile(SKILL / "assets/cases/wind.gif", self.root / "跑步 A B.gif")
        (self.root / "rig.json").write_text("{}", encoding="utf8")

    def cli(self, *args, ok=True, root=None):
        cmd = [sys.executable, "-B", "-S", str(CLI), *args, "--root", str(root or self.root)]
        proc = subprocess.run(cmd, cwd=self.base, capture_output=True,
                              env=dict(os.environ, PYTHONIOENCODING="cp1252"))
        if not ok:
            self.assertNotEqual(proc.returncode, 0, proc.stdout)
            return
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def action(self, kind="read", take=None, *args, actor="信使", action="跑步", ok=True):
        flags = ["--actor", actor, "--action", action, *args]
        if take:
            flags.extend(("--take", take))
        return self.cli(kind, *flags, ok=ok)

    def show(self, take, **kwargs):
        return self.action("show", take, "--preview", "跑步 A B.gif", "--source", "rig.json",
                           "--choices", "AB", "--note", "A 小风，B 大风", **kwargs)

    def offer(self, take="p1", **kwargs):
        return self.action("offer", take, "--option", "轻快短步", "手持",
                           "--option", "压低疾跑", "收起", "--option", "大步腾空", "手持",
                           "--note", "沿用街景，保留跟随的小无人机", **kwargs)

    def angle_cli(self, *args):
        command = [sys.executable, "-B", str(SKILL / "scripts/angles.py"), *args]
        subprocess.run(command, cwd=self.root, capture_output=True, check=True)

    def angle_fixture(self, name="挂饰", source="0"):
        self.angle_cli("sheet", "--image", SKILL.parents[1] / "examples/angles/charm.png",
                       "--source-deg", source, "--out", name)
        self.angle_cli("pick", name+"/angles.json", "--between", "2", "3",
                       "--out", name+"/已选")

    def test_angle_choice_survives_new_session_without_accepting_a_preview(self):
        self.angle_fixture()
        sheet = ("--sheet", "挂饰/angles.json", "--note", "挂饰朝向")
        self.offer()
        self.action("angles", "p1", *sheet, ok=False)
        self.action("choose", "p1", "--choice", "B", "--gear", "A", "--note", "低身")
        self.action("angles", "p1", *sheet)
        self.assertNotIn("target_cw", self.action()["angles"])
        self.action("show", "p1", "--preview", "跑步 A B.gif", "--note", "还没选", ok=False)
        self.action("angles", "p1", *sheet, "--selection", "挂饰/已选/selection.json")
        state = self.action("read", "p1")
        self.assertEqual(state["prompt"]["selection"]["choice"], "B")
        self.assertEqual(state["angles"]["target_cw"], 45)
        self.assertEqual(state["angles"]["sheet"]["status"], "ok")
        self.assertEqual(state["angles"]["selection"]["status"], "ok")
        self.assertIsNone(state["last_shown"])
        self.assertIsNone(state["approved"])
        self.assertEqual(state["rounds"], 0)
        self.action("show", "p1", "--preview", "跑步 A B.gif", "--note", "跑步一版")
        shown = self.action()
        self.assertIsNone(shown["angles"])
        self.assertEqual(shown["versions"]["p1"]["angles"]["target_cw"], 45)
        self.assertEqual(shown["versions"]["p1"]["selection"]["gear_choice"], "A")
        self.action("angles", "p1", *sheet, ok=False)

    def test_rebuilt_chart_invalidates_only_the_old_direction(self):
        self.angle_fixture()
        self.angle_fixture("新图", "90")
        self.offer()
        self.action("choose", "p1", "--choice", "C", "--note", "腾空")
        self.action("angles", "p1", "--sheet", "挂饰/angles.json", "--note", "原图",
                    "--selection", "挂饰/已选/selection.json")
        original = self.log.read_bytes()
        (self.root/"挂饰/angles.png").write_bytes(b"replaced")
        self.assertEqual(self.action()["angles"]["image"]["status"], "changed")
        self.action("show", "p1", "--preview", "跑步 A B.gif", "--note", "表已更改", ok=False)
        self.action("angles", "p1", "--sheet", "挂饰/angles.json", "--note", "错误图", ok=False)
        self.assertEqual(original, self.log.read_bytes())
        self.action("angles", "p1", "--sheet", "新图/angles.json", "--note", "重新校准",
                    "--replace-sheet")
        pending = self.action()
        self.assertNotIn("target_cw", pending["angles"])
        self.assertEqual(pending["prompt"]["selection"]["choice"], "C")
        self.assertEqual(pending["rounds"], 0)
        self.action("angles", "p1", "--sheet", "新图/angles.json", "--note", "旧选项",
                    "--selection", "挂饰/已选/selection.json", ok=False)
        (self.root/"新图/layer.png").unlink()
        self.assertEqual(self.action()["angles"]["layer"]["status"], "missing")
        self.action("angles", "p1", "--sheet", "新图/angles.json", "--note", "缺件",
                    "--selection", "新图/已选/selection.json", ok=False)

    def test_angles_without_text_menu_are_local_and_can_be_hidden(self):
        self.angle_fixture()
        self.angle_fixture("另一张", "90")
        sheet = ("--sheet", "挂饰/angles.json", "--note", "只改这一段")
        self.action("angles", "v2", *sheet)
        self.action("angles", "v2", *sheet, "--selection", "另一张/已选/selection.json", ok=False)
        self.action("angles", "v2", *sheet, "--selection", "挂饰/已选/selection.json")
        self.action("angles", "v2", *sheet, "--hidden")
        self.show("v1", action="待机")
        self.assertIsNone(self.action(action="待机")["angles"])
        self.assertTrue(self.action()["angles"]["hidden"])
        self.assertNotIn("target_cw", self.action()["angles"])
        self.assertIsNone(self.action()["profile"])
        self.action("show", "v2", "--preview", "跑步 A B.gif", "--note", "不显示挂饰")
        self.assertTrue(self.action()["versions"]["v2"]["angles"]["hidden"])
        (self.root / "挂饰/angles.json").write_text("{}", encoding="utf8")
        self.assertEqual(self.action()["versions"]["v2"]["angles"]["sheet"]["status"], "changed")
        self.action("angles", "v3", *sheet, ok=False)

    def test_recommendation_waits_even_after_restart_and_cannot_skip_to_new_id(self):
        def act(kind="read", take=None, *args, **kw):
            return self.action(kind, take, *args, actor="狐灵", action="普攻", **kw)
        act("offer", "p1", "--option", "一拍定格", "沿用装备", "--option", "错拍回旋", "沿用装备",
            "--option", "腾空回落", "沿用装备", "--recommend", "B", "--note", "推荐错拍，等玩家选")
        saved = act()
        self.assertEqual(saved["prompt"]["recommend"], "B")
        self.assertIsNone(saved["prompt"]["selection"])
        self.assertEqual(saved["next_step"], "choose_motion")
        before = self.log.read_bytes()
        act("show", "unrelated", "--preview", "跑步 A B.gif", "--note", "跳过选择", ok=False)
        self.assertEqual(before, self.log.read_bytes())
        act("choose", "p1", "--choice", "recommended", "--note", "玩家选了按推荐")
        picked = act()
        self.assertEqual(picked["prompt"]["selection"]["choice"], "B")
        self.assertEqual(picked["next_step"], "show_direction_sheet")
        self.assertIsNone(picked["approved"])
        self.assertEqual(picked["rounds"], 0)

    def test_recommendation_is_local_to_current_set_and_can_be_overridden(self):
        pair = ("--option", "原地停顿", "无", "--option", "腾空回落", "无", "--note", "两种演法")
        self.action("offer", "p1", *pair, "--recommend", "C", ok=False)
        self.action("offer", "p1", *pair, "--recommend", "A")
        self.action("choose", "p1", "--choice", "B", "--note", "改选另一个")
        picked = self.action()
        self.assertEqual(picked["prompt"]["selection"]["choice"], "B")
        self.assertEqual(picked["next_step"], "review_poses")
        self.offer("p2")
        self.action("choose", "p2", "--choice", "recommended", "--note", "没有推荐", ok=False)
        self.action("choose", "p1", "--choice", "recommended", "--note", "过期推荐", ok=False)
        self.assertEqual(self.action()["next_step"], "choose_motion")

    def test_b_requires_direction_even_before_a_sheet_exists(self):
        self.action("offer", "p1", "--option", "平静", "手持", "--option", "警戒", "保留外观",
                    "--option", "放松", "无", "--note", "本次待机")
        self.assertEqual(self.action()["next_step"], "choose_motion")
        self.action("choose", "p1", "--choice", "B", "--note", "选了动作")
        self.assertEqual(self.action()["next_step"], "show_direction_sheet")
        before = self.log.read_bytes()
        self.action("show", "p1", "--preview", "跑步 A B.gif", "--note", "跳过", ok=False)
        self.show("new", ok=False)
        self.assertEqual(before, self.log.read_bytes())
        self.angle_fixture()
        sheet = ("--sheet", "挂饰/angles.json", "--note", "本段方向")
        self.action("angles", "p1", *sheet)
        self.assertEqual(self.action()["next_step"], "wait_direction")
        self.action("angles", "p1", *sheet, "--selection", "挂饰/已选/selection.json")
        self.assertEqual(self.action()["next_step"], "review_poses")
        (self.root/"挂饰/angles.png").write_bytes(b"changed")
        self.assertEqual(self.action()["next_step"], "check_direction_files")
        self.action("angles", "p1", *sheet, "--hidden", ok=False)
        self.action("choose", "p1", "--choice", "C", "--note", "换成空手")
        self.assertEqual(self.action()["next_step"], "review_poses")
        self.assertIsNone(self.action()["angles"])

    def test_previously_delivered_batch_replays_without_a_direction_file(self):
        self.offer()
        self.action("choose", "p1", "--choice", "B", "--orientation", "player", "--note", "玩家指定")
        self.action("show", "p1", "--preview", "跑步 A B.gif", "--note", "旧预览")
        events = [json.loads(line) for line in self.log.read_text(encoding="utf8").splitlines()]
        events[1].pop("orientation")
        self.log.write_bytes(b"".join((json.dumps(e)+"\n").encode() for e in events))
        before = self.log.read_bytes()
        state = self.action()
        self.assertEqual(state["last_shown"], "p1")
        self.assertIsNone(state["next_step"])
        self.assertEqual(before, self.log.read_bytes())

    def test_resume_prompts_then_mix_one_action_before_showing(self):
        self.offer()
        index = self.cli("read", "--actor", "信使")
        self.assertEqual(index["actions"]["跑步"]["prompt_id"], "p1")
        pending = self.action("read", "p1")
        self.assertEqual(pending["versions"], {})
        self.assertIsNone(pending["last_shown"])
        self.assertEqual(pending["prompt"]["options"]["B"]["gear"], "收起")
        self.assertIsNone(pending["prompt"]["selection"])
        self.action("choose", "p1", "--choice", "B", "--gear", "A", "--orientation", "player", "--note", "玩家指定沿用原方向")
        resumed = self.action()
        picked = resumed["prompt"]["selection"]
        self.assertEqual((picked["motion"], picked["gear"], picked["gear_choice"]),
                         ("压低疾跑", "手持", "A"))
        self.assertFalse(resumed["recent"])
        self.assertFalse(resumed["current"] or resumed["approved"] or resumed["direction"])
        self.assertEqual(resumed["rounds"], 0)
        self.action("show", "p1", "--preview", "跑步 A B.gif", "--note", "单版短样")
        result = self.action()
        self.assertIsNone(result["prompt"])
        self.assertEqual(result["versions"]["p1"]["selection"], picked)
        self.assertEqual(result["current"], {"take": "p1", "choice": None})
        self.assertEqual(result["versions"]["p1"]["choices"], "")
        self.action("accept", "p1", "--choice", "B", "--note", "用错文字编号", ok=False)
        self.action("accept", "p1", "--note", "单版验收")

    def test_custom_state_overrides_one_action_and_does_not_change_profile(self):
        self.cli("profile", "--actor", "信使", "--note", "手持外观")
        self.offer()
        self.offer(action="待机")
        self.offer(actor="旅人")
        default = self.action("choose", "p1", "--choice", "B", "--note", "同一套")
        self.assertEqual(default["prompt"]["selection"]["gear"], "收起")
        self.action("choose", "p1", "--choice", "B", "--appearance", "本次不显示",
                    "--note", "步子不变")
        selection = self.action()["prompt"]["selection"]
        self.assertEqual(selection["gear"], "本次不显示")
        self.assertIsNone(selection["gear_choice"])
        self.assertIsNone(self.action(action="待机")["prompt"]["selection"])
        self.assertIsNone(self.action(actor="旅人")["prompt"]["selection"])
        self.assertEqual(self.action()["profile"], "手持外观")

    def test_replaced_text_options_are_not_failed_animations(self):
        self.show("v1")
        self.action("reject", "v1", "--note", "第一次")
        self.offer()
        self.action("offer", "p2", "--option", "短步", "无", "--option", "大步", "无",
                    "--note", "换一批")
        state = self.action()
        self.assertEqual(state["rounds"], 1)
        self.assertEqual(state["last_shown"], "v1")
        self.assertEqual(state["current"]["take"], "v1")
        self.assertEqual(len(state["recent"]), 2)
        before = self.log.read_bytes()
        self.offer(ok=False)
        self.offer("v1", ok=False)
        self.action("choose", "p1", "--choice", "A", "--note", "过期", ok=False)
        self.action("choose", "p2", "--choice", "C", "--note", "无此版", ok=False)
        self.action("choose", "p2", "--choice", "A", "--gear", "C", "--note", "无此装备", ok=False)
        self.action("choose", "p2", "--choice", "A", "--gear", "B", "--appearance", "无",
                    "--note", "来源冲突", ok=False)
        self.action("reject", "p2", "--note", "未制作", ok=False)
        self.action("show", "p2", "--preview", "跑步 A B.gif", "--note", "未选定", ok=False)
        self.assertEqual(before, self.log.read_bytes())
        self.action("restore", "v1", "--choice", "A", "--note", "回去")
        self.assertIsNone(self.action()["prompt"])

    def test_options_are_validated_and_direct_previews_remain_independent(self):
        pair = ("--option", "平稳走", "无")
        for bad in (pair, pair * 4, (*pair, "--option", "", "无")):
            self.action("offer", "p1", *bad, "--note", "无效选项", ok=False)
        self.assertFalse(self.log.exists())
        self.offer()
        self.action("choose", "p1", "--choice", "C", "--orientation", "delegated", "--note", "指定方向代选")
        self.show("p1", ok=False)
        self.show("v2")
        self.assertIsNone(self.action()["prompt"])
        self.assertNotIn("selection", self.action()["versions"]["v2"])
        self.action("choose", "p1", "--choice", "A", "--note", "已过期", ok=False)

    def test_blank_read_and_profile(self):
        self.assertEqual(self.cli("read"), {"actors": {}})
        self.assertFalse(self.log.parent.exists())
        self.cli("profile", "--actor", "信使", "--note", "朝右，保留帽子")
        self.show("v1")
        self.show("v1", actor="旅人")
        self.assertIsNone(self.action(actor="旅人")["profile"])
        self.assertEqual(self.action()["profile"], "朝右，保留帽子")
        self.assertEqual(self.cli("read")["actors"], {"信使": ["跑步"], "旅人": ["跑步"]})

    def test_pick_fix_approve_restore_do_not_overwrite(self):
        preview = self.root / "跑步 A B.gif"
        before = preview.read_bytes()
        self.show("v1")
        self.action("pick", "v1", "--choice", "B", "--note", "风大，跑姿不动")
        self.action("fix", "v1", "--choice", "B", "--note", "只修肩口")
        state = self.action()
        self.assertEqual(state["current"], {"take": "v1", "choice": "B"})
        self.assertIsNone(state["approved"])
        self.assertEqual(state["rounds"], 0)
        self.show("v2")
        self.assertEqual(self.action()["direction"]["choice"], "B")
        self.assertEqual(self.action()["direction"]["note"], "风大，跑姿不动")
        self.action("accept", "v2", "--choice", "B", "--note", "这版定下")
        self.show("v3")
        self.action("restore", "v2", "--choice", "B", "--note", "返回认可版")
        state = self.action()
        self.assertEqual(state["approved"]["choice"], "B")
        self.assertEqual(state["current"]["take"], "v2")
        self.assertEqual(state["last_shown"], "v3")
        self.assertEqual(preview.read_bytes(), before)

    def test_repeated_rejection_one_per_batch_and_separate_actions(self):
        self.show("v1", action="待机")
        for n, stage in enumerate(("diagnose", "change", "reference"), 1):
            tag = f"v{n}"
            self.show(tag)
            for _ in range(2):
                self.action("reject", tag, "--note", "只改速度仍然显得急")
            state = self.action()
            self.assertEqual((state["rounds"], state["next_if_revising"]), (n, stage))
        self.assertEqual(self.action(action="待机")["rounds"], 0)
        self.show("v4")
        self.action("accept", "v4", "--choice", "A", "--note", "保留")
        self.assertEqual(self.action()["rounds"], 0)

    def test_missing_or_changed_preview_and_portable_paths(self):
        self.show("v1")
        other = self.base / "克隆"
        shutil.copytree(self.root, other)
        state = self.cli("read", "--actor", "信使", "--action", "跑步", root=other)
        self.assertEqual(state["versions"]["v1"]["preview"]["status"], "ok")
        self.assertNotIn(str(self.root), self.log.read_text(encoding="utf8"))
        preview = self.root / "跑步 A B.gif"
        preview.write_bytes(b"changed")
        (self.root / "rig.json").unlink()
        version = self.action()["versions"]["v1"]
        self.assertEqual(version["preview"]["status"], "changed")
        self.assertEqual(version["source"]["status"], "missing")
        self.action("accept", "v1", "--choice", "B", "--note", "定稿", ok=False)
        preview.unlink()
        self.action("restore", "v1", "--choice", "B", "--note", "退回", ok=False)
        self.assertEqual(self.action()["versions"]["v1"]["preview"]["status"], "missing")

    def test_invalid_decisions_and_incomplete_log_preserved(self):
        self.show("v1")
        initial = self.log.read_bytes()
        self.show("v1", ok=False)
        self.action("pick", "v1", "--choice", "C", "--note", "无此选项", ok=False)
        self.action("reject", "v1", "--choice", "B", "--note", "仅不喜欢 B", ok=False)
        self.action("accept", "v1", "--note", "不明确", ok=False)
        self.action("restore", "v2", "--choice", "A", "--note", "无此版本", ok=False)
        self.assertEqual(self.log.read_bytes(), initial)
        broken = initial + b'{"event":'
        self.log.write_bytes(broken)
        self.show("v2", ok=False)
        self.assertEqual(self.log.read_bytes(), broken)

    def test_outside_project_and_unknown_fields_rejected(self):
        outside = self.base / "unrelated.gif"
        outside.write_bytes(b"outside")
        for name in ("../unrelated.gif", str(outside), r"C:\private.png", r"\\remote\pic.png"):
            self.action("show", "v1", "--preview", name, "--note", "无效", ok=False)
        self.cli("profile", "--actor", "信使", "--note", "帽子", "--chat", "private", ok=False)
        self.assertFalse(self.log.exists())

    def test_one_version_and_lock(self):
        self.action("show", "s1", "--preview", "跑步 A B.gif", "--note", "一组预览")
        self.action("accept", "s1", "--note", "保留")
        before = self.log.read_bytes()
        lock = self.log.with_name(".writing")
        lock.write_text("other writer", encoding="ascii")
        self.show("v2", ok=False)
        self.assertEqual(self.log.read_bytes(), before)
        self.assertEqual(lock.read_text(encoding="ascii"), "other writer")
        self.assertEqual(self.action()["approved"]["take"], "s1")


if __name__ == "__main__":
    unittest.main()
