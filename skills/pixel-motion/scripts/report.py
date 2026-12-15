"""Preview a small opt-in PixelMotion report. No workspace or chat scanning."""
import argparse
import hashlib
import http.client
import json
from pathlib import Path
import re
import secrets
import sys
from urllib.parse import urlsplit


VERSION = "0.1.0-alpha.38"
CONFIG = Path(__file__).resolve().with_name("inbox.json")
ROUTE = "/v1/reports"
STAGES = ("安装", "站稿", "拼装", "待机", "行走", "跑步", "跳跃", "攻击", "其他动作", "预览", "导出")
ISSUES = ("无法启动", "生成失败", "交付内容不符", "泄露中间稿", "造型偏差", "方向错误", "比例异常",
          "手和物品粘连", "装备不合理", "近远侧重复", "部件被覆盖", "颈肩挤压", "断裂", "穿模",
          "脚底滑动", "卡顿", "局部冻结", "动作突跳", "像木偶", "突然惊醒", "动作太弹", "动作不自然",
          "三版太像", "脸部模糊", "循环接缝", "文件不可用", "其他")
OUTCOMES = ("还没解决", "部分改善", "已经解决", "未复测")


def canonical(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()


def validate(payload):
    if not isinstance(payload, dict) or set(payload) != {"version", "id", "reports"}:
        raise ValueError("Unexpected fields")
    if not isinstance(payload["id"], str) or not re.fullmatch("[0-9a-f]{32}", payload["id"]):
        raise ValueError("Invalid receipt ID")
    if not isinstance(payload["version"], str) or not re.fullmatch(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}-alpha\.[0-9]{1,4}", payload["version"]):
        raise ValueError("Invalid release")
    rows = payload["reports"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= 8:
        raise ValueError("Expected 1 to 8 issues")
    for row in rows:
        if (not isinstance(row, list) or len(row) != 3 or row[0] not in STAGES
                or row[1] not in ISSUES or row[2] not in OUTCOMES):
            raise ValueError("Only predefined issue labels are accepted")
    if len({tuple(row) for row in rows}) != len(rows):
        raise ValueError("Duplicate issue")


def destination():
    if not CONFIG.exists():
        return None
    url = json.loads(CONFIG.read_text(encoding="utf-8-sig"))["endpoint"]
    if not url:
        return None
    address = urlsplit(url)
    if (not address.hostname or not re.fullmatch(r"[a-z0-9.-]+", address.hostname)
            or url != "https://" + address.hostname + ROUTE):
        raise ValueError("Expected the configured HTTPS inbox URL")
    return url


def prepare(rows, receipt=None):
    payload = dict(version=VERSION, id=secrets.token_hex(16) if receipt is None else receipt,
                   reports=rows)
    validate(payload)
    url = destination()
    token = hashlib.sha256(canonical([url, payload])).hexdigest() if url else None
    return dict(endpoint=url, payload=payload, confirmation=token)


def post(url, payload):
    # No redirects, cookies, environment credentials, or automatic retries.
    conn = http.client.HTTPSConnection(urlsplit(url).hostname, timeout=8)
    try:
        conn.request("POST", ROUTE, body=canonical(payload),
                     headers={"Content-Type":"application/json", "User-Agent":"PixelMotion"})
        response = conn.getresponse()
        if response.status not in (200, 201):
            raise ValueError("Inbox did not confirm receipt")
        reply = json.loads(response.read(512))
        if reply != {"receipt": payload["id"]}:
            raise ValueError("Missing or mismatched receipt")
        return reply
    finally:
        conn.close()


def submit(rows, receipt, approved):
    if not receipt or not approved:
        raise ValueError("Preview and explicit consent required")
    draft = prepare(rows, receipt)
    if not draft["endpoint"] or approved != draft["confirmation"]:
        raise ValueError("Missing destination or changed preview. Ask again.")
    return post(draft["endpoint"], draft["payload"])


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=["status", "preview", "send"])
    cli.add_argument("--issue", action="append", nargs=3, metavar=("STAGE","ISSUE","RESULT"))
    cli.add_argument("--receipt")
    cli.add_argument("--confirmed", help="Preview digest, only after the player approves this report")
    args = cli.parse_args()
    try:
        if args.mode == "status":
            result = dict(endpoint=destination(), version=VERSION, stages=STAGES, issues=ISSUES, outcomes=OUTCOMES)
        elif args.mode == "preview":
            result = prepare(args.issue)
        else:
            result = submit(args.issue, args.receipt, args.confirmed)
        print(json.dumps(result, ensure_ascii=False))
    except (OSError, http.client.HTTPException, ValueError, TypeError, KeyError, AttributeError):
        print("No confirmed receipt. Do not report success or retry automatically.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
