"""No external requests: check disclosure, destination and acknowledgement handling."""
from pathlib import Path
import json
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent / "skills/fh-pixel-motion/scripts"))
import report


class Reports(unittest.TestCase):
    rows = [["待机", "动作突跳", "还没解决"], ["拼装", "断裂", "已经解决"]]

    def test_preview_is_local_and_uses_fresh_receipts(self):
        with patch.object(report, "post") as post:
            a = report.prepare(self.rows)
            b = report.prepare(self.rows)
            self.assertNotEqual(a["payload"]["id"], b["payload"]["id"])
            self.assertEqual(set(a["payload"]), {"id", "version", "reports"})
            self.assertEqual(a["payload"]["reports"], self.rows)
            post.assert_not_called()

    def test_reject_arbitrary_content(self):
        for rows in ([], self.rows*2, [["待机", "C:/private", "还没解决"]], self.rows*6):
            with self.assertRaises(ValueError):
                report.prepare(rows)
        data = report.prepare(self.rows)["payload"]
        with self.assertRaises(ValueError):
            report.validate(dict(data, chat="private"))

    def test_missing_approval_modified_labels_and_destination(self):
        with patch.object(report, "post") as post:
            draft = report.prepare(self.rows)
            receipt = draft["payload"]["id"]
            token = draft["confirmation"]
            self.assertTrue(token)
            for args in [(self.rows,receipt,None),(self.rows[:1],receipt,token),(self.rows,"a"*32,token)]:
                with self.assertRaises(ValueError):
                    report.submit(*args)
            for dest in (None,"https://another.example/v1/reports"):
                with patch.object(report,"destination",return_value=dest), self.assertRaises(ValueError):
                    report.submit(self.rows,receipt,token)
            post.assert_not_called()

    def test_inbox_rejects_non_https_and_ambiguous_addresses(self):
        for url in ("http://local/v1/reports","https://name@example.com/v1/reports",
                    "https://example.com/v1/reports?a=1"):
            with patch.object(Path,"read_text",return_value=json.dumps({"endpoint":url})):
                with self.assertRaises(ValueError):
                    report.destination()

    def test_exact_ack_required(self):
        draft = report.prepare(self.rows)
        rid = draft["payload"]["id"]
        with patch("http.client.HTTPSConnection") as http:
            response = http.return_value.getresponse.return_value
            for status, data in [(302,{}),(201,{"receipt":"other"}),(200,{"ok":True}),(500,{})]:
                response.status, response.read.return_value = status,json.dumps(data).encode()
                with self.assertRaises(ValueError):
                    report.submit(self.rows,rid,draft["confirmation"])
            response.status = 201
            response.read.return_value = json.dumps({"receipt":rid}).encode()
            self.assertEqual(report.submit(self.rows,rid,draft["confirmation"]),{"receipt":rid})
            self.assertEqual(http.return_value.request.call_count,5)
            self.assertEqual(json.loads(http.return_value.request.call_args.kwargs["body"]),draft["payload"])

    def test_release_matches_skill(self):
        package = json.loads((Path(__file__).parent/"plugin.json").read_text(encoding="utf8"))
        self.assertEqual(package["version"], report.VERSION)
