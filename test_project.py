"""Regression for offline round trips. No lookup in the draft library after pack."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from zipfile import ZipFile

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent / "skills/fh-pixel-motion/scripts"))
import project

FIXTURE = ROOT / "Art/Previews/PixelMotion-Internal/blueprint01"


@unittest.skipUnless(FIXTURE.is_dir() and (ROOT / ".pixel-motion/draft_archetypes").is_dir(),
                     "needs project fixtures")
class PortableTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.home = Path(tmp.name)
        cls.base = cls.home / "base.zip"
        cls.manifest = project.pack(FIXTURE / "actor/actor.json", FIXTURE / "review/motions.json",
                                    ROOT, cls.base)

    def test_open_save_reopen(self):
        opened = self.home / "打开 工程"
        doc = project.reopen(self.base, opened)
        self.assertEqual(doc["source_size"], [112, 144])
        self.assertEqual([m["count"] for m in doc["playback"]["motions"]], [12, 14, 10, 18])
        for image in (opened / "render").glob("*.png"):
            with Image.open(image) as new, Image.open(FIXTURE / "review" / image.name) as original:
                self.assertEqual(new.size, original.size)
                self.assertEqual(project.digest(new.tobytes()), project.digest(original.tobytes()))
        actor = opened / "actor/actor.json"
        rig = json.loads(actor.read_bytes())
        next(x for x in rig["links"] if x["id"] == "tail")["rest"] += 5
        actor.write_bytes(project.encode(rig))
        (opened / "private.txt").write_bytes(b"local only")
        second = self.home / "copy.zip"
        changed = project.save(opened, second)
        self.assertEqual(project.reopen(second), changed)
        self.assertNotEqual(doc["playback"]["motions"][0]["frame_rgba_sha256"],
                            changed["playback"]["motions"][0]["frame_rgba_sha256"])
        with ZipFile(second) as z:
            self.assertEqual(set(z.namelist()), {"project.json", *doc["files"]})
        self.assertEqual(project.load_project(self.base)[0], self.manifest)

    def broken(self, name, replace):
        out = self.home / name
        with ZipFile(self.base) as z, ZipFile(out, "w") as copy:
            for member in z.namelist():
                data = replace(member, z.read(member))
                if data is not None:
                    copy.writestr(member, data)
        return out

    def test_no_fallback_or_partial_output(self):
        for file in ("blueprints/run_chase.json", "actor/tail.png"):
            broken = self.broken(Path(file).name + ".zip", lambda n, b: None if n == file else b)
            with self.assertRaisesRegex(ValueError, file):
                project.reopen(broken, self.home / "failed")
            self.assertFalse((self.home / "failed").exists())

    def test_modified_bytes_rejected(self):
        bad = self.broken("bad.zip", lambda n, b: b + b" " if n == "actor/actor.json" else b)
        with self.assertRaisesRegex(ValueError, "actor/actor.json"):
            project.reopen(bad)

    def test_invalid_archive_path(self):
        bad = self.broken("extra.zip", lambda n, b: b)
        with ZipFile(bad, "a") as archive:
            archive.writestr("../outside.txt", b"unexpected")
        with self.assertRaisesRegex(ValueError, "清单之外"):
            project.reopen(bad, self.home / "invalid")
        self.assertFalse((self.home / "outside.txt").exists())

    def test_invalid_layer_and_action_names(self):
        for ids in ([".."], ["../foo"], ["a\\b"], ["CON"], ["x", "X"], ["C:foo"]):
            with self.assertRaises(ValueError):
                project.identifiers(ids, 32)

    def test_incompatible_runtime(self):
        def mismatch(name, data):
            if name != "project.json":
                return data
            doc = json.loads(data)
            doc["runtime"]["renderer"] = "other"
            return project.encode(doc)
        with self.assertRaisesRegex(ValueError, "渲染器"):
            project.reopen(self.broken("old.zip", mismatch))
