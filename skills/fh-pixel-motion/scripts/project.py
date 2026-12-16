"""Portable PixelMotion projects. Archives contain data only, never executable code."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import platform
import re
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile, ZipInfo

import PIL
from PIL import Image

from archetypes import ROOT, compile_locomotion, extract_rig_metrics
from locomotion import generate

FORMAT = "pixel-motion/locomotion-1"
ENGINE = ["scripts/" + name + ".py" for name in (
    "archetypes", "locomotion", "motion_core", "rig", "layer_review", "hands",
    "proportions", "joint_motion", "readability", "detail", "preview"
)] + ["references/archetype.schema.json"]
MB = 1024 * 1024


def digest(data):
    return sha256(data).hexdigest()


def runtime():
    files = {name: digest((ROOT / name).read_bytes().replace(b"\r\n", b"\n")) for name in ENGINE}
    return {"renderer": digest(encode(files)), "python": platform.python_version(),
            "pillow": PIL.__version__}


def encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2,
                       allow_nan=False) + "\n").encode("utf8")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def identifiers(names, limit):
    require(isinstance(names, list) and 0 < len(names) <= limit, "部件或动作数量不合法")
    for name in names:
        require(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", name)
                and not re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", name),
                f"不支持的文件标识 {name!r}")
    require(len(set(n.lower() for n in names)) == len(names), "文件标识重复")
    return names


def read_file(root, name):
    path = root / name
    require(path.resolve().is_relative_to(root.resolve()), f"文件在工程外 {name}")
    require(path.is_file(), f"缺少文件 {name}")
    require(path.stat().st_size <= 8 * MB, f"文件过大 {name}")
    return path.read_bytes()


def read_sources(read, ids):
    sources = {}

    def get(name):
        data = read(name)
        require(len(data) <= 8 * MB and sum(map(len, sources.values())) + len(data) <= 64 * MB,
                f"工程超出大小限制 {name}")
        sources[name] = data
        return data

    actor = json.loads(get("actor/actor.json"))
    require("order" in actor and "chains" in actor and "links" in actor,
            "需要移动绑定 actor.json，站姿 rig.json 尚不能直接导入")
    for layer in identifiers(actor["order"], 96):
        get(f"actor/{layer}.png")
    for key in identifiers(ids, 32):
        get(f"blueprints/{key}.json")
    return sources


def load_project(path, *, editing=False):
    """On save only, accept changes to source files in a previously opened project."""
    def collect(read):
        doc = json.loads(read("project.json"))
        require(doc["format"] == FORMAT, "工程版本不兼容")
        require(doc["runtime"]["renderer"] == runtime()["renderer"], "渲染器版本不符，请用配套工具")
        ids = doc["motions"]

        def checked(name):
            data = read(name)
            if not editing:
                require(doc["files"].get(name) == digest(data), f"文件校验失败 {name}")
            return data

        sources = read_sources(checked, ids)
        if not editing:
            require(set(doc["files"]) == set(sources), "工程清单与依赖不一致")
        return doc, sources

    if editing:
        return collect(lambda name: read_file(path, name))
    require(path.stat().st_size <= 72 * MB, "工程包过大")
    with ZipFile(path) as archive:
        names = set(archive.namelist())
        require(len(names) == len(archive.infolist()) <= 130, "工程包有重名或过多文件")
        require(sum(i.file_size for i in archive.infolist()) <= 65 * MB, "工程解包过大")

        def read(name):
            require(name in names, f"缺少文件 {name}")
            require(archive.getinfo(name).file_size <= 8 * MB, f"文件过大 {name}")
            return archive.read(name)

        doc, sources = collect(read)
        require(names == set(sources) | {"project.json"}, "包内有清单之外的文件")
        return doc, sources


def render(sources, ids, columns, *, review=None):
    rig = json.loads(sources["actor/actor.json"])
    w, h = rig["size"]
    require(all(type(n) is int and 0 < n <= 1024 for n in (w, h))
            and type(columns) is int and 1 <= columns <= 16 and 1 <= rig["fps"] <= 120,
            "画布、帧率或图集列数不合法")
    art = rig["art"] = {}
    grid = None
    for layer in rig["order"]:
        with Image.open(BytesIO(sources[f"actor/{layer}.png"]), formats=["PNG"]) as img:
            grid = grid or img.size
            require(img.size == grid and img.width * img.height * len(rig["order"]) <= 24000000,
                    f"源画布尺寸不一致或过大 {layer}")
            art[layer] = img.convert("RGBA")
    metrics = extract_rig_metrics(rig, art)
    playback = {"size": [w, h], "origin": rig["origin"], "fps": rig["fps"],
                "columns": columns, "alpha": "straight", "filter": "nearest", "motions": []}
    atlases = {}
    pixels = 0
    for key in ids:
        raw = sources[f"blueprints/{key}.json"]
        bp = json.loads(raw)
        require(bp["id"] == key, f"动作标识不符 {key}")
        plan = compile_locomotion(bp, metrics)
        count = plan.count
        size = (columns * w, ((count + columns - 1) // columns) * h)
        pixels += size[0] * size[1]
        require(pixels <= 24000000 and count <= 240, "图集超出工程限制")
        sampler = generate(rig, plan)
        image = key + ".png"
        atlas = atlases[image] = Image.new("RGBA", size)
        hashes = []
        for i in range(count):
            frame = sampler.frame(i)[0]
            hashes.append(digest(frame.tobytes()))
            atlas.paste(frame, (i % columns * w, i // columns * h))
        motion = dict(archetype_id=key, archetype_scope=bp["scope"], archetype_sha256=digest(raw),
                      title=bp["meta"]["title"], image=image, count=count, travel=plan.travel,
                      duration_ms=count * 1000 / plan.fps, frame_rgba_sha256=hashes)
        playback["motions"].append(motion)
        if review:
            old = review[1]["motions"][len(playback["motions"]) - 1]
            for field in ("image", "count", "duration_ms", "travel", "archetype_scope", "archetype_sha256"):
                require(old[field] == motion[field], f"与原记录不符 {key}.{field}")
            with Image.open(review[0] / image, formats=["PNG"]) as original:
                require(original.size == size and original.convert("RGBA").tobytes() == atlas.tobytes(),
                        f"与原图集像素不符 {image}")
    if review:
        for k in playback.keys() - {"motions"}:
            require(playback[k] == review[1][k], f"与原播放设置不符 {k}")
    return playback, list(grid), atlases


def write_project(out, sources, ids, columns, review=None):
    playback, grid, _ = render(sources, ids, columns, review=review)
    doc = {"format": FORMAT, "runtime": runtime(), "motions": ids, "source_size": grid,
           "playback": playback, "files": {k: digest(v) for k, v in sources.items()}}
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        for name, blob in {"project.json": encode(doc), **sources}.items():
            archive.writestr(ZipInfo(name), blob, compress_type=ZIP_DEFLATED)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("xb") as f:
        f.write(data.getbuffer())
    return doc


def pack(actor, motions, root, out):
    review = json.loads(motions.read_bytes())
    ids = identifiers([row["archetype_id"] for row in review["motions"]], 32)
    origins = {"draft": root / ".pixel-motion/draft_archetypes",
               "formal": ROOT / "archetypes/locomotion"}
    scopes = {row["archetype_id"]: row["archetype_scope"] for row in review["motions"]}

    def read(name):
        folder, file = name.split("/")
        if folder == "actor":
            return read_file(actor.parent, actor.name if file == "actor.json" else file)
        return read_file(origins[scopes[Path(file).stem]], file)

    return write_project(out, read_sources(read, ids), ids, review["columns"], (motions.parent, review))


def save(folder, out):
    doc, sources = load_project(folder, editing=True)
    return write_project(out, sources, doc["motions"], doc["playback"]["columns"])


def reopen(path, out=None):
    doc, sources = load_project(path)
    expected = doc["playback"]
    actual, grid, atlases = render(sources, doc["motions"], expected["columns"])
    for old, new in zip(expected["motions"], actual["motions"]):
        for i, (a, b) in enumerate(zip(old["frame_rgba_sha256"], new["frame_rgba_sha256"])):
            require(a == b, f"{new['archetype_id']} 第 {i+1} 帧像素不符，请核对 Python 和 Pillow 版本")
    require(grid == doc["source_size"] and actual == expected, "重建的画布或播放数据不符")
    if out is not None:
        out.mkdir(parents=True, exist_ok=False)
        for name, data in {"project.json": encode(doc), **sources,
                           "render/motions.json": encode(actual)}.items():
            dest = out / name
            dest.parent.mkdir(exist_ok=True)
            dest.write_bytes(data)
        for name, atlas in atlases.items():
            atlas.save(out / "render" / name)
    return doc


def main():
    parser = argparse.ArgumentParser(description="FH-PixelMotion 移动工程 · 新建、校验、打开、另存")
    commands = parser.add_subparsers(dest="command", required=True)
    for cmd in ("pack", "verify", "open", "save"):
        sub = commands.add_parser(cmd)
        if cmd == "pack":
            sub.add_argument("--actor", type=Path, required=True)
            sub.add_argument("--motions", type=Path, required=True)
            sub.add_argument("--root", type=Path, default=Path.cwd())
        else:
            sub.add_argument("source", type=Path)
        if cmd != "verify":
            sub.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "pack":
            doc = pack(args.actor, args.motions, args.root, args.out)
        elif args.command == "save":
            doc = save(args.source, args.out)
        else:
            doc = reopen(args.source, getattr(args, "out", None))
    except (OSError, BadZipFile, ValueError, KeyError, TypeError, IndexError, ArithmeticError,
            RecursionError, AttributeError, RuntimeError, Image.DecompressionBombError) as error:
        parser.exit(1, f"工程处理失败 · {error}\n")
    count = sum(row["count"] for row in doc["playback"]["motions"])
    print(f"{args.command} 完成 · {len(doc['motions'])} 个动作 · {count} 帧 · "
          f"{doc['playback']['fps']} FPS · {getattr(args, 'out', None) or args.source}")


if __name__ == "__main__":
    main()
