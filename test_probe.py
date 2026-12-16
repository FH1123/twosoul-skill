"""Exercise the image intake tool with real sample files and edge cases."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

ROOT = Path(__file__).resolve().parent
SCRIPT = ROOT / "skills" / "fh-pixel-motion" / "scripts" / "probe.py"
SAMPLE = ROOT / "examples" / "courier"


class IntakeTests(unittest.TestCase):
    def inspect(self, path):
        original = hashlib.sha256(path.read_bytes()).hexdigest()
        raw = subprocess.check_output([sys.executable, "-B", str(SCRIPT), str(path)])
        info = json.loads(raw)
        self.assertEqual(original, info["sha256"])
        self.assertEqual(original, hashlib.sha256(path.read_bytes()).hexdigest())
        return info

    def test_frame(self):
        info = self.inspect(SAMPLE / "frames" / "00.png")
        self.assertEqual(info["canvas_stored_px"], [112, 88])
        self.assertEqual(info["alpha_bounds_xyxy_exclusive"], [8, 8, 87, 80])

    def test_container(self):
        sheet = self.inspect(SAMPLE / "run.png")
        self.assertEqual(sheet["container_frames"], 1)
        self.assertEqual(sheet["canvas_stored_px"], [448, 352])
        gif = self.inspect(SAMPLE / "run.gif")
        self.assertEqual(gif["container_frames"], 16)
        self.assertIsNone(gif["alpha_bounds_xyxy_exclusive"])

    def test_no_reliable_bounds(self):
        with TemporaryDirectory() as tmp:
            file = Path(tmp) / "输入 测试.png"
            for color in [(0, 0, 0, 0), (12, 34, 56, 255)]:
                Image.new("RGBA", (17, 21), color).save(file)
                self.assertIsNone(self.inspect(file)["alpha_bounds_xyxy_exclusive"])
            file.write_bytes(b"Invalid PNG")
            result = subprocess.run([sys.executable, "-B", str(SCRIPT), str(file)],
                                    capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(result.stdout)


if __name__ == "__main__":
    unittest.main()
