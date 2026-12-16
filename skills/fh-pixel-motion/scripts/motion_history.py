"""Local PixelMotion handoff. No network, global profile, media writes, or guessed approvals."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import sys

ORIENTATIONS = ("ask", "none", "player", "delegated")
EVENTS = ("profile", "offer", "choose", "angles", "show", "pick", "fix", "reject", "accept", "restore")
MAX_LOG = 4 * 1024 * 1024
MAX_ASSET = 256 * 1024 * 1024


def require(ok, message):
    if not ok:
        raise ValueError(message)


def text(value, limit=60):
    require(isinstance(value, str) and 0 < len(value) <= limit
            and value.strip() == value and value.isprintable(), "Use a short single-line value.")
    return value


def relative(value):
    name = text(value, 400).replace("\\", "/")
    path = PureWindowsPath(name)
    require(not path.anchor and ":" not in name and
            all(p not in ("", ".", "..") and p == p.rstrip(" .") for p in name.split("/")),
            "Use an existing file relative to the project root.")
    return name


def stamp(root, name):
    name = relative(name)
    file = (root / name).resolve(strict=True)
    require(file.is_relative_to(root) and file.is_file() and
            not file.is_relative_to(root / ".pixel-motion"), "Asset must be in this project.")
    require(0 < file.stat().st_size <= MAX_ASSET, "Choose a non-empty preview or manifest up to 256 MiB.")
    digest = hashlib.sha256()
    with file.open("rb") as src:
        for block in iter(lambda: src.read(1024 * 1024), b""):
            digest.update(block)
    return {"path": name, "sha256": digest.hexdigest()}


def check(root, item):
    try:
        actual = stamp(root, item["path"])
        return "ok" if actual == item else "changed"
    except FileNotFoundError:
        return "missing"
    except (OSError, RuntimeError, ValueError):
        return "unverified"


def handoff(root):
    folder = root / ".pixel-motion"
    file = folder / "history.jsonl"
    require(folder.resolve() == folder and file.resolve() == file and
            not folder.is_symlink() and not file.is_symlink(), "Cannot use a linked handoff.")
    return file


def angle_files(root, event):
    """Validate local selector outputs without requiring Pillow or loading a rig."""
    def read(key):
        item = stamp(root, event.get(key))
        path = root / item["path"]
        require(path.stat().st_size < 65536, "Use a small prop manifest.")
        info = json.loads(path.read_text(encoding="utf-8-sig"))
        require(isinstance(info, dict) and info.get("schema") == 1, "Invalid prop manifest.")
        event[key] = item
        return info

    sheet = read("sheet")
    require(sheet.get("directions") == {str(i+1): 30*i for i in range(12)}
            and isinstance(sheet.get("layer_sha256"), str), "Use angles.json.")
    parent = PureWindowsPath(event["sheet"]["path"]).parent
    for name, field in (("layer", "layer_sha256"), ("angles", "board_sha256")):
        if field in sheet:
            item = stamp(root, (parent / (name + ".png")).as_posix())
            require(item["sha256"] == sheet[field], "The prop or its direction chart changed.")
            event["image" if name == "angles" else "layer"] = item
    if "selection" in event:
        choice = read("selection")
        require(choice.get("sheet_sha256") == event["sheet"]["sha256"]
                and choice.get("layer_sha256") == sheet["layer_sha256"],
                "This choice belongs to a different item sheet.")
        event["target_cw"] = choice.get("target_cw")


def check_asset(asset):
    require(isinstance(asset, dict) and set(asset) == {"path", "sha256"},
            "Expected a file and digest.")
    relative(asset["path"])
    require(len(text(asset["sha256"], 64)) == 64, "Invalid digest.")


def set_angles(data, event, fields):
    take, prompt, previous = event["take"], data["prompt"], data["angles"]
    require(take not in data["takes"], "Use a new batch for a different version.")
    if prompt:
        require(prompt["take"] == take and prompt["selection"], "Choose the motion first.")
    require(take not in data["offered"] or prompt, "This prompt has expired.")
    check_asset(event.get("sheet"))
    fields.add("sheet")
    for key in ("layer", "image"):
        if key in event:
            fields.add(key)
            check_asset(event[key])
    if "replace_sheet" in event:
        require(previous and event["replace_sheet"] is True and previous["take"] == take
                and previous["sheet"]["path"] != event["sheet"]["path"]
                and "selection" not in event and "hidden" not in event,
                "Replace a pending sheet with a fresh one in a new directory before choosing.")
        fields.add("replace_sheet")
    elif previous:
        require(previous["take"] == take and previous["sheet"] == event["sheet"],
                "Use the current batch and the unchanged direction sheet.")
    if "selection" in event:
        fields.update(("selection", "target_cw"))
        check_asset(event["selection"])
        angle = event.get("target_cw")
        require(type(angle) in (int, float) and 0 <= angle < 360, "Invalid screen angle.")
    elif "hidden" in event:
        fields.add("hidden")
        require(event["hidden"] is True, "Expected a hidden item.")
    require(set(event) == fields, "Use a selection or hide this item.")
    data["angles"] = {k: v for k, v in event.items()
                      if k not in ("schema", "event", "actor", "action", "replace_sheet")}


def draft(data, event, fields):
    """Keep short production options separate from real, file-backed previews."""
    take = event["take"]
    if event["event"] == "offer":
        require(take not in data["offered"] and take not in data["takes"],
                "Use a fresh ID for a new set of prompts.")
        if "recommend" in event:
            fields.add("recommend")
        require(set(event) == fields | {"options"}, "Expected prompt summaries and optional recommendation.")
        rows = event["options"]
        require(isinstance(rows, list) and len(rows) in (2, 3), "Give two or three options.")
        options = {}
        for label, row in zip("ABC", rows):
            require(isinstance(row, list) and len(row) == 2, "Give a motion and appearance per option.")
            options[label] = {"motion": text(row[0], 160), "gear": text(row[1], 100)}
        data["offered"].add(take)
        data["prompt"] = {"take": take, "note": event["note"], "options": options,
                          "selection": None}
        if "recommend" in event:
            label = text(event["recommend"], 1)
            require(label in options, "Recommend one of the offered motions.")
            data["prompt"]["recommend"] = label
        return

    prompt = data["prompt"]
    require(prompt and prompt["take"] == take, "Choose from the current prompts for this action.")
    require(set(event) <= fields | {"choice", "gear", "appearance", "orientation"} and
            not ("gear" in event and "appearance" in event),
            "Choose a gear label or a custom appearance, not both.")
    options = prompt["options"]
    if event.get("choice") == "recommended":
        require("recommend" in prompt, "No recommendation saved for this offer.")
        choice = prompt["recommend"]
    else:
        choice = text(event.get("choice"), 1)
    require(choice in options, "Unknown motion label.")
    if "appearance" in event:
        gear_choice, gear = None, text(event["appearance"], 100)
    else:
        gear_choice = text(event.get("gear", choice), 1)
        require(gear_choice in options, "Unknown gear label.")
        gear = options[gear_choice]["gear"]
    mode = event.get("orientation", "none" if gear in ("无", "空手", "不显示", "本次不显示", "本段不显示") else "ask")
    require(mode in ORIENTATIONS, "Check orientation on this action.")
    prompt["selection"] = {"orientation": mode, "choice": choice, "motion": options[choice]["motion"],
                           "gear_choice": gear_choice, "gear": gear, "note": event["note"]}


def apply(state, event):
    """Replay validated events. A comparison batch has one ID even when it contains A/B/C."""
    require(isinstance(event, dict) and event.get("schema") == 1, "Unexpected handoff format.")
    kind = event.get("event")
    require(kind in EVENTS, "Unexpected event.")
    actor = text(event.get("actor"))
    fields = {"schema", "event", "actor", "note"}
    text(event.get("note"), 300)
    person = state.setdefault(actor, {"profile": None, "actions": {}})
    if kind == "profile":
        require(set(event) == fields, "Unexpected profile fields.")
        person["profile"] = event["note"]
        return

    action, take = text(event.get("action")), text(event.get("take"))
    fields.update(("action", "take"))
    data = person["actions"].setdefault(action, {
        "takes": {}, "approved": None, "current": None, "direction": None,
        "declined": {}, "history": [], "offered": set(), "prompt": None, "angles": None})
    takes = data["takes"]
    if kind in ("offer", "choose"):
        draft(data, event, fields)
        data["angles"] = None
        return
    if kind == "angles":
        set_angles(data, event, fields)
        return
    if kind == "show":
        require(take not in takes, "Use one fresh ID per delivered batch.")
        fields.update(("preview", "choices"))
        require(event.get("choices") in ("", "AB", "ABC"), "Use AB, ABC or no labels.")
        for field in ("preview", "source"):
            if field == "source" and field not in event:
                continue
            fields.add(field)
            check_asset(event.get(field))
        if take in data["offered"]:
            prompt = data["prompt"]
            require(prompt and prompt["take"] == take and prompt["selection"] and not event["choices"],
                    "Use the chosen prompt ID for one preview, or a new ID for a separate batch.")
            takes[take] = dict(event, selection=prompt["selection"])
        else:
            takes[take] = event
        angle = data["angles"]
        if angle and angle["take"] == take:
            require("target_cw" in angle or angle.get("hidden"), "Resolve the direction sheet first.")
            takes[take] = dict(takes[take], angles=angle)
        data["angles"] = None
        data["prompt"] = None
        data["current"] = {"take": take, "choice": None}
    else:
        require(take in takes, "Unknown take. Check the actor, action and batch.")
        choices = takes[take]["choices"]
        choice = event.get("choice")
        if "choice" in event:
            fields.add("choice")
            require(len(text(choice, 1)) == 1 and choice in choices, "Unknown choice for this batch.")
        if kind == "pick":
            require(choice, "A selection needs a label.")
        if kind in ("accept", "restore") and choices:
            require(choice, "Specify the exact label for the comparison.")
        if kind == "reject":
            require(not choice, "Reject only a whole batch, not a single alternative.")
            data["declined"][take] = event["note"]
        elif kind != "fix" or choice or not choices:
            data["current"] = {"take": take, "choice": choice}
        direction = data["direction"]
        selected = direction and (direction["take"], direction["choice"]) == (take, choice)
        if kind in ("pick", "restore") or (kind == "fix" and choice and not selected):
            data["direction"] = dict(data["current"], note=event["note"])
        if kind in ("accept", "restore", "pick"):
            data["prompt"] = None
            data["angles"] = None
        if kind == "accept":
            data["approved"] = dict(data["current"], note=event["note"])
            data["direction"] = None
            data["declined"].clear()
    require(set(event) == fields, "Unexpected fields for this event.")
    data["history"].append({k: event[k] for k in ("event", "take", "choice", "note") if k in event})


def load(file):
    state = {}
    if file.exists():
        require(file.is_file() and file.stat().st_size <= MAX_LOG and file.stat().st_nlink == 1,
                "Check the handoff file before continuing.")
        raw = file.read_bytes()
        require(raw.endswith(b"\n"), "Incomplete handoff. Original kept.")
        for line in raw.splitlines():
            apply(state, json.loads(line.decode("utf-8")))
    return state


def next_step(data):
    prompt, angle = data["prompt"], data["angles"]
    if angle:
        if angle.get("hidden"):
            return "review_poses"
        if any(angle[key].get("status", "ok") != "ok" for key in ANGLE_FILES if key in angle):
            return "check_direction_files"
        return "review_poses" if "target_cw" in angle else "wait_direction"
    if prompt:
        if not prompt["selection"]:
            return "choose_motion"
        return "show_direction_sheet" if prompt["selection"]["orientation"] == "ask" else "review_poses"
    return None


def record(root, event):
    """Add a player decision without changing earlier versions, even for a restore."""
    file = handoff(root)
    file.parent.mkdir(exist_ok=True)
    lock = file.with_name(".writing")
    with lock.open("x", encoding="ascii"):
        pass
    try:
        state = load(file)
        # Check new deliveries here so previously delivered projects still replay.
        if event["event"] == "show":
            pending = state.get(event.get("actor"), {}).get("actions", {}).get(event.get("action"))
            if pending:
                require(next_step(pending) != "choose_motion" or event.get("choices") in ("AB", "ABC"),
                        "Wait for a motion choice before recording a single preview. A recommendation is not a choice.")
                require(next_step(pending) not in ("show_direction_sheet", "wait_direction"),
                        "Show the actual direction sheet and wait for the player before animation.")
                if pending["angles"]:
                    require(event["take"] == pending["angles"]["take"], "Use the selected direction batch.")
        apply(state, event)
        if event["event"] == "show":
            take = state[event["actor"]]["actions"][event["action"]]["takes"][event["take"]]
            angles = take.get("angles")
            if angles and not angles.get("hidden"):
                require(all(check(root, angles[key]) == "ok" for key in ANGLE_FILES if key in angles),
                        "Direction assets changed. Check the selected prop before recording the preview.")
        if event["event"] in ("pick", "restore", "accept") or (
                event["event"] == "fix" and event.get("choice")):
            takes = state[event["actor"]]["actions"][event["action"]]["takes"]
            require(check(root, takes[event["take"]]["preview"]) == "ok",
                    "The preview is missing or changed. Verify an intact version first.")
        line = (json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
        require((file.stat().st_size if file.exists() else 0) + len(line) <= MAX_LOG,
                "Handoff full. Original kept.")
        with file.open("ab") as out:
            out.write(line)
            out.flush()
            os.fsync(out.fileno())
    finally:
        lock.unlink()
    return state


ANGLE_FILES = ("sheet", "selection", "layer", "image")


def angle_summary(root, angle):
    if not angle:
        return None
    result = dict(angle)
    for key in ANGLE_FILES:
        if key in angle:
            result[key] = {"path": angle[key]["path"], "status": check(root, angle[key])}
    return result


def summary(root, state, actor=None, action=None, take=None):
    if actor is None:
        require(not action and not take, "Choose an actor first.")
        return {"actors": {name: list(info["actions"]) for name, info in state.items()}}
    require(actor in state, "No such actor in this project.")
    person = state[actor]
    result = {"actor": actor, "profile": person["profile"]}
    if action is None:
        require(not take, "Choose an action first.")
        result["actions"] = {name: {"current": data["current"], "approved": data["approved"],
                                    "angles_id": data["angles"]["take"] if data["angles"] else None,
                                    "prompt_id": data["prompt"]["take"] if data["prompt"] else None}
                             for name, data in person["actions"].items()}
        return result
    require(action in person["actions"], "No such action for this actor.")
    data = person["actions"][action]
    takes, declined = data["takes"], data["declined"]
    last = next(reversed(takes), None)
    ids = {last: None} if last else {}
    for key in ("current", "approved", "direction"):
        if data[key]:
            ids[data[key]["take"]] = None
    if take and not any(data[k] and data[k]["take"] == take for k in ("prompt", "angles")):
        require(take in takes, "No such take.")
        ids[take] = None
    files = {}
    for key in ids:
        entry = takes[key]
        files[key] = {"note": entry["note"], "choices": entry["choices"]}
        if "selection" in entry:
            files[key]["selection"] = entry["selection"]
        if "angles" in entry:
            files[key]["angles"] = angle_summary(root, entry["angles"])
        for field in ("preview", "source"):
            if field in entry:
                item = entry[field]
                files[key][field] = {"path": item["path"], "status": check(root, item)}
    n = len(declined)
    result.update(action=action, last_shown=last, current=data["current"], approved=data["approved"],
                  direction=data["direction"], prompt=data["prompt"], angles=angle_summary(root, data["angles"]),
                  rounds=n, next_if_revising=("reference" if n >= 3 else "change" if n == 2
                                              else "diagnose" if n else "follow_request"),
                  declined=list(declined.items())[-3:], versions=files, recent=data["history"][-6:])
    result["next_step"] = next_step(result)
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=("read", *EVENTS))
    cli.add_argument("--root", required=True, type=Path, help="Player project directory")
    for name in ("actor", "action", "take", "choice", "note", "preview", "source", "choices"):
        cli.add_argument("--" + name)
    cli.add_argument("--option", action="append", dest="options", nargs=2,
                     metavar=("MOTION", "GEAR"), help="offer: repeat in A/B/C order")
    cli.add_argument("--recommend", choices=("A","B","C"),
                     help="offer: suggested label only. After confirmation choose --choice recommended")
    cli.add_argument("--gear", help="choose: appearance label, defaults to the motion label")
    cli.add_argument("--appearance", help="choose: custom appearance for this action only")
    cli.add_argument("--orientation", choices=ORIENTATIONS,
                     help="choose: ask by default for visible gear, none if absent, player if specified, delegated if explicitly requested")
    cli.add_argument("--sheet", help="angles: project-relative angles.json")
    result_flags = cli.add_mutually_exclusive_group()
    result_flags.add_argument("--selection", help="angles: project-relative selection.json")
    result_flags.add_argument("--hidden", action="store_true", default=None,
                              help="angles: hide this item for this action")
    result_flags.add_argument("--replace-sheet", action="store_true", default=None,
                              help="angles: offer a rebuilt sheet, discarding only the old angle")
    args = cli.parse_args()
    try:
        root = args.root.resolve(strict=True)
        require(root.is_dir() and root != Path(root.anchor), "Choose a project folder.")
        values = {k: v for k, v in vars(args).items() if k not in ("root", "mode") and v is not None}
        if args.mode == "read":
            require(set(values) <= {"actor", "action", "take"}, "Read accepts only filters.")
            state = load(handoff(root))
        else:
            event = dict(schema=1, event=args.mode, **values)
            if args.mode == "angles":
                angle_files(root, event)
            if args.mode == "show":
                event.setdefault("choices", "")
                for name in ("preview", "source"):
                    if name in event:
                        event[name] = stamp(root, event[name])
            state = record(root, event)
        result = summary(root, state, args.actor, args.action, args.take)
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        print(json.dumps(result, ensure_ascii=False))
    except (ValueError, OSError, RuntimeError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
