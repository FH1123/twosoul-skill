"""Side-view idle cycle for an articulated, layered PixelMotion rig."""
import argparse
import hashlib
from copy import copy
import json
import math
from pathlib import Path

from PIL import Image, ImageChops
from preview import layout, save_gif, save_webp
from detail import compare as compare_detail
from rig import check, read_rig, checked_pose, pose
from layer_review import (appearance_review, bind_landmarks, guide_visibility,
                          validate_landmarks, visible_samples)
from motion_core import (MotionRenderer, attach, body_regions, check_head_follow, follow_head,
                         grid_pose, knee, offset, pixel_wave, rotation, style_clock, style_follow, turn)
from hands import select_hands
from joint_motion import sample, review as review_motion
from regions import inspect as inspect_regions

N = 48
RAD = math.pi / 180


class Idle(MotionRenderer):
    def __init__(self, path, amount=1, *, style_mode=None):
        data, ref, self.parts = read_rig(path)
        check((data["view"], data["facing"]) == ("side", "right"), "Use a right-facing side rig")
        check(0 < amount <= 2, "Amount must be in (0, 2]")
        self.version = data["version"]
        rest, _ = pose(self.parts, {})
        self.appearance = appearance_review(ref, rest) if ref is not None else None
        self.amount, self.size = amount, rest.size
        if data["reference_mode"] == "exact":
            check(not ImageChops.difference(rest.convert("RGBa"), ref.convert("RGBa")).getbbox(alpha_only=False),
                  "Rest pose differs from reference")
        cfg = data["idle"]
        if style_mode is None:
            style_mode = cfg.get("style_mode", "legacy")
        self.count, _ = style_clock(style_mode, N, 50)
        # Independent follow ratios for sway, lift and nod. Keep the original
        # vertical path when damping it would push the jaw behind a collar.
        if "head_follow" in cfg:
            check_head_follow(cfg["head_follow"])
        self.head_follow = style_follow(style_mode, cfg.get("head_follow"))
        body = cfg["body"]
        check(len(body) in (3, 4), "Map hips, chest, optional neck, head")
        self.root, self.chest, self.head = body[0], body[1], body[-1]
        self.neck = body[2] if len(body) == 4 else None
        self.legs, self.arms = cfg["legs"], cfg["arms"]
        self.lag = cfg.get("lag", {})
        check(len(self.legs) == len(self.arms) == 2, "Supply two legs and two arms")
        self.p = {k: tuple(part["pivot"]) for k, part in self.parts.items()}
        mapped = set()
        for parent, chain in [(None, cfg["body"])] + [(self.root, s) for s in self.legs] + [
                (self.chest, s) for s in self.arms]:
            check(parent is None or len(chain) == 3, "Map three joints per limb")
            for k in chain:
                check(k not in mapped and k in self.parts and self.parts[k]["parent"] == parent,
                      f"Missing, duplicate or misparented joint: {k}")
                mapped.add(k)
                parent = k
        self.mapped = mapped
        self.preflight = {}
        self.structure = data.setdefault("structure", {})
        check(isinstance(self.structure, dict), "Invalid structure")
        joints = self.structure.setdefault("joints", {})
        check(isinstance(joints, dict), "Invalid structure.joints")
        for joint in sorted(mapped - {self.root}):
            joints.setdefault(joint, [3, 1])
        masks = {}
        checked_pose(data, self.parts, "rest", self.preflight, masks)
        rules = self.structure.get("guide_visibility")
        if rules:
            check(ref is not None, "guide_visibility needs a native guide")
            failed = guide_visibility(ref, masks["rest"], rules)["failed"]
            check(not failed, f"Guide visibility failed: {failed}. Recheck rig.py before animating")
        for key in ("fold", "reach"):
            if key in data.get("tests", {}):
                checked_pose(data, self.parts, key, self.preflight)
        check(set(self.lag) <= set(self.parts)-mapped, "Only map secondary layers in lag")
        for a, delay in self.lag.values():
            check(math.isfinite(a) and math.isfinite(delay), "Invalid lag")
        self.bones = []
        for thigh, shin, foot in self.legs:
            h, k, f = (self.p[n] for n in (thigh, shin, foot))
            u, v = math.dist(h, k), math.dist(k, f)
            check(h[1] < k[1] < f[1] and (k[0]-h[0])*(f[1]-h[1]) >= (f[0]-h[0])*(k[1]-h[1]),
                  "Check knee bend and hip/ankle heights in side view")
            self.bones.append((u, v))
        self.unit = sum(u+v for u,v in self.bones)/80
        # Short legs travel less than 0.08 pixels per tick near mid-breath.
        # Keep the movement visible without speeding up the clock or scarf.
        self.sampling = cfg.get("sampling", "detail")
        check(self.sampling in ("detail", "soft"), "Choose detail or soft sampling")
        self.samples = cfg.get("samples", 12 if self.unit < .8 else 4)
        check(self.samples in (4, 12) and type(self.samples) is int, "Use 4 or 12 samples")
        # Reserve flexion for rigs whose standing legs are nearly straight.
        extra = min(.10, .14*self.unit, max(0, .8-self.unit)*1.5)
        self.lift = cfg.get("lift_px", .74*self.unit+extra)*amount
        check(math.isfinite(self.lift) and self.lift > 0, "Use a positive lift_px")
        self.settle = 0
        for (thigh, _, foot), (u,v) in zip(self.legs, self.bones):
            dx, dy = offset(self.p[foot], self.p[thigh])
            reach = math.sqrt(max(0, (u+v)**2-dx**2))
            self.settle = max(self.settle, dy+self.lift+.13*self.unit-reach)
        self.stand = rest
        self.hand_styles = cfg.get("hand_styles", {})
        self.parts = select_hands(self.parts, self.hand_styles)
        self.anchors = bind_landmarks(masks["rest"], rules or {})
        # A substitute hand has different artwork. Use its own palm and points.
        swapped = {name for name, style in self.hand_styles.items()
                   if style != data.get("hands", {}).get(name, {}).get("style")}
        self.anchors = [a for a in self.anchors if a[1] not in swapped]
        selected = {}
        selected_rest, _ = pose(self.parts, {}, layers=selected)
        if "visibility" in cfg:
            validate_landmarks(selected_rest, selected, cfg["visibility"])
            self.anchors.extend(bind_landmarks(selected, cfg["visibility"]))
        for name,part in self.parts.items():
            if "_hand" in part:
                palm = tuple(part["_hand"]["palm"])
                self.anchors.append(("palm/"+name, name, palm, 1))
        auto, self.hidden_at_rest = visible_samples(selected)
        self.anchors.extend(auto)
        super().__init__(parts=self.parts, root=self.root, head=self.head, mapped=mapped,
                         anchors=self.anchors, structure=self.structure, unit=self.unit,
                         face_box=cfg.get("face_box"), sampling=self.sampling,
                         samples=self.samples, label="idle", style_mode=style_mode)

    def solve(self, frame):
        t = math.tau*(frame % self.count)/self.count
        amp = self.amount
        breath = amp*math.sin(t-.12*math.cos(t))
        sway = math.sin(t-.32)
        x, y = self.p[self.root]
        flat = (1, 1)
        out = {self.root: (x, y+self.settle-self.lift*sway, 0, flat)}

        def origin(n):
            parent = self.parts[n]["parent"]
            return attach(out[parent], offset(self.p[n], self.p[parent]))

        # Move the shoulder chain without pumping fine costume details in size.
        out[self.chest] = (*origin(self.chest), -1.8*RAD*breath,
                           (1+.015*breath, 1+.03*breath))
        if self.neck:
            out[self.neck] = (*origin(self.neck), out[self.chest][2], flat)
        hx, hy = origin(self.head)
        # The head nods less than the shoulders. Neck follows the chest anchor.
        target = (hx, hy+self.unit*breath, -.65*RAD*amp*math.sin(t-.22), flat)
        if self.style_mode == "crisp":
            # Stage the breath as a stepped wave through the upper chain.
            # Solve knees continuously before snapping every pivot together.
            step = math.tau / self.count
            wave = max(1, round(self.lift + .45*self.unit*amp))
            for name, delay in ((self.chest, 0), (self.neck, 1), (self.head, 1)):
                if name is None:
                    continue
                px, py = self.p[name]
                dy = pixel_wave(t-.32-delay*step, wave)
                dx = pixel_wave(t+.32, min(1, self.unit)*amp) if name == self.head else 0
                out[name] = px-dx, py+round(self.settle)-dy, 0, flat
        else:
            out[self.head] = follow_head(target, (*self.p[self.head], 0, flat), self.head_follow)
        for (thigh, shin, foot), (u, v) in zip(self.legs, self.bones):
            h, f = origin(thigh), self.p[foot]
            k = knee(h, f, u, v)
            out[thigh] = (*h, rotation(offset(self.p[shin], self.p[thigh]), offset(k,h)), flat)
            out[shin] = (*k, rotation(offset(f,self.p[shin]), offset(f,k)), flat)
            out[foot] = (*f, 0, flat)
        for i, (upper, lower, hand) in enumerate(self.arms):
            swing = (1 if i == 0 else -.65)*RAD*amp
            out[upper] = (*origin(upper), swing*math.sin(t), flat)
            out[lower] = (*origin(lower), -swing*math.sin(t-.15), flat)
            out[hand] = (*origin(hand), -swing*math.sin(t-.27), flat)

        def extra(name):
            if name not in out:
                parent = self.parts[name]["parent"]
                extra(parent)
                a, delay = self.lag.get(name, (0, 0))
                angle = out[parent][2]+RAD*a*amp*math.sin(t-delay)
                out[name] = (*origin(name), angle, flat)
        for name in self.parts:
            extra(name)
        return grid_pose(out) if self.style_mode == "crisp" else out

    def cycle(self):
        frames, keys = [], []
        self.motion_samples = []
        self.occlusion_review = []
        for k in range(self.count+1):
            state = self.solve(k)
            try:
                frame = self.raster(state)
            except ValueError as exc:
                raise ValueError(f"Frame {k+1}: {exc}") from exc
            if k == self.count:
                check(frame.tobytes() == frames[0].tobytes(), "Loop mismatch")
                break
            frames.append(frame)
            if self.pose_checks["occlusion"]:
                self.occlusion_review.append(dict(frame=k+1, changes=self.pose_checks["occlusion"]))
            points = state.copy()
            chains = {}
            for hip, knee_id, ankle in self.legs:
                # Fixed local foot axis tracks rotation, not the shape of a toe.
                axis = (ankle, "axis")
                points[axis] = attach(state[ankle], (1,0))
                chains["knee/"+knee_id] = hip, knee_id, ankle
                chains["ankle/"+ankle] = knee_id, ankle, axis
            angles = sample(points, chains)
            for name, info in self.pose_checks.get("hands", {}).items():
                angles["wrist/"+name] = info["signed_deg"]
            self.motion_samples.append(angles)
            keys.append({n: [round(x, 4), round(y, 4)] for n,(x,y,_,_) in state.items()})
        for _,_,foot in self.legs:
            l,_,r,b = self.parts[foot]["image"].getbbox()
            sole = (l, b-2, r, b)
            check(len({fr.crop(sole).tobytes() for fr in frames}) == 1, f"Sole changed: {foot}")
        return frames, keys


def pivot(rig):
    soles = [rig.parts[foot]["image"].getbbox()[3] for _,_,foot in rig.legs]
    return round(rig.p[rig.root][0]), max(soles)


def key_poses(rig, folder, background=None, ground_y=None, verify=False):
    """Render only anchor poses, or verify that the inspected art still matches."""
    # Find the true highest and lowest hips from the solver, without baking a cycle.
    states = [rig.solve(k) for k in range(rig.count)]
    by_height = lambda k: states[k][rig.root][1]
    indices = sorted({0, rig.count//2, rig.count-1, min(range(rig.count), key=by_height), max(range(rig.count), key=by_height)})
    if rig.style_mode == "crisp":
        indices = sorted(set(indices) | {rig.count//4, 3*rig.count//4})
    frames = {"stand": rig.stand}
    for k in indices:
        frames[f"key-{k:02d}"] = rig.raster(states[k])
    bg, (origin,) = layout([list(frames.values())], pivot(rig), background, ground_y)
    if not verify:
        folder.mkdir(parents=True, exist_ok=False)
    report = dict(version=rig.version, amount=rig.amount, face_box=rig.face_box,
                  hand_styles=rig.hand_styles, sampling=rig.sampling, samples=rig.samples, pivot=pivot(rig), origin=origin,
                  visual_review_required=True, keys=indices, images={})
    if rig.head_follow != [1, 1, 1]:
        report["head_follow"] = rig.head_follow
    if rig.style_mode != "legacy":
        report.update(style_mode=rig.style_mode, frames=rig.count)
    for name, frame in frames.items():
        scene = bg.copy()
        scene.paste(frame, origin, frame.getchannel("A"))
        for suffix, image in (("", frame), ("-scene", scene)):
            file = folder/(name+suffix+".png")
            digest = hashlib.sha256(image.tobytes()).hexdigest()
            if verify:
                with Image.open(file) as old:
                    check(old.format == "PNG" and old.size == image.size and old.mode == image.mode
                          and old.tobytes() == image.tobytes(), f"Recheck changed pose: {file.name}")
            else:
                image.save(file)
            report["images"][file.name] = digest
    # This is evidence of what was rendered, never an automatic visual approval.
    file = folder/"poses.json"
    raw = json.dumps(report, indent=2)
    if verify:
        check(file.read_text(encoding="utf8") == raw, "Recheck changed pose settings")
    else:
        file.write_text(raw, encoding="utf8")
    return report


def review_cycle(rig, out, keys, tick, origin):
    """Read the saved frames and the encoded preview, not the in-memory motion."""
    boxes = body_regions(rig, keys)
    dx, dy = origin
    with Image.open(out/"idle.gif") as gif:
        regions = {k: (max(0,l+dx), max(0,t+dy), min(gif.width,r+dx), min(gif.height,b+dy))
                   for k,(l,t,r,b) in boxes.items()}
    review = {"structure": rig.preflight, "visual_review_required": True,
              "appearance": rig.appearance,
              "occlusion": {"anchors":rig.anchors, "review":rig.occlusion_review,
                            "hidden_at_rest":rig.hidden_at_rest,
                            "checked_frames":len(keys) if rig.anchors else 0},
              "joint_motion": review_motion(rig.motion_samples, [tick]*rig.count, True),
              "native": inspect_regions(out/"frames", boxes, tick=tick, loop=True),
              "preview": inspect_regions(out/"idle.gif", regions, loop=True)}
    stand = rig.stand
    detail_boxes = {"head": boxes["head_core"], "chest": boxes["joint_"+rig.chest],
                    "waist": boxes["joint_"+rig.root]}
    report = compare_detail(out, stand, origin, tick, rig.count, detail_boxes)
    review["detail"] = report
    (out/"review.json").write_text(json.dumps(review, indent=2), encoding="utf8")
    check(review["preview"]["known_timing"] and review["preview"]["total_ms"] == rig.count*tick,
          "Recheck exported idle.gif frame delays")


def save_cycle(rig, out, frames, keys, tick, background, ground_y):
    w,h = rig.size
    (out/"frames").mkdir(parents=True)
    atlas = Image.new("RGBA", (8*w, ((rig.count+7)//8)*h))
    for i, frame in enumerate(frames):
        frame.save(out/"frames"/f"{i:02}.png")
        atlas.paste(frame, ((i%8)*w, (i//8)*h))
    atlas.save(out/"idle.png")
    origin, = save_gif(out/"idle.gif", [frames], tick, pivot(rig), rig.face_colors, background, ground_y)
    save_webp(out/"idle.webp", [frames], 1000/tick, pivot(rig), background, ground_y)
    report = dict(version=rig.version, frames=rig.count, tick_ms=tick, total_ms=rig.count*tick, amount=rig.amount,
                  face_mode="crisp" if rig.face_box else "soft",
                  size=[w,h], pivot=pivot(rig), columns=8, hand_styles=rig.hand_styles, sampling=rig.sampling, samples=rig.samples, lift_px=rig.lift,
                  settle_px=rig.settle, joints=keys, face_box=rig.face_box)
    if rig.head_follow != [1, 1, 1]:
        report["head_follow"] = rig.head_follow
    if rig.style_mode != "legacy":
        report["style_mode"] = rig.style_mode
    (out/"idle.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    review_cycle(rig, out, keys, tick, origin)

def export(path, out, amount=1, tick=50, face="auto", background=None, ground_y=None,
           *, poses_only=False, reviewed=None, style_mode=None):
    check(not out.exists(), "Choose a new output directory")
    check(type(tick) is int and 20 <= tick <= 500 and tick % 10 == 0, "Use 20..500 ms in 10 ms steps")
    check(face in ("auto","soft","crisp","both"), "Invalid face mode")
    rig = Idle(path, amount, style_mode=style_mode)
    _, tick = style_clock(rig.style_mode, N, tick)
    if face in ("crisp","both"):
        check(rig.face_box, "Set idle.face_box before comparing facial details")
    if face == "soft":
        rig.face_box = None
    if poses_only:
        check(reviewed is None, "Choose a single pose review stage")
        return key_poses(rig, out, background, ground_y)
    if reviewed is not None:
        key_poses(rig, reviewed, background, ground_y, verify=True)
    if face == "both":
        soft = copy(rig)
        soft.face_box = None
        a, keys = soft.cycle()
        b, other_keys = rig.cycle()
        check(keys == other_keys, "Motion changed during face comparison")
        layout([a,b], pivot(rig), background, ground_y)
        save_cycle(soft,out/"soft",a,keys,tick,background,ground_y)
        save_cycle(rig,out/"crisp",b,keys,tick,background,ground_y)
        save_gif(out/"scene.gif", [a,b], tick, pivot(rig), rig.face_colors, background, ground_y)
        return a,b
    frames, keys = rig.cycle()
    layout([frames], pivot(rig), background, ground_y)
    save_cycle(rig,out,frames,keys,tick,background,ground_y)
    return frames


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("rig", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--tick-ms", type=int, default=50)
    cli.add_argument("--amount", type=float, default=1)
    cli.add_argument("--style-mode", choices=("legacy", "fluid", "crisp"))
    cli.add_argument("--face", choices=("auto","soft","crisp","both"), default="auto")
    cli.add_argument("--background", type=Path)
    cli.add_argument("--ground-y", type=int)
    stage = cli.add_mutually_exclusive_group(required=True)
    stage.add_argument("--poses-only", action="store_true", help="Save only native key poses and their game scenes")
    stage.add_argument("--reviewed", type=Path, help="Folder of key poses you already inspected")
    args = cli.parse_args()
    try:
        export(args.rig, args.out, args.amount, args.tick_ms, args.face, args.background, args.ground_y,
               poses_only=args.poses_only, reviewed=args.reviewed, style_mode=args.style_mode)
        if args.poses_only:
            print("Inspect the actual poses in their scenes. Only after visual review use --reviewed with this folder.")
        else:
            print("Before delivery inspect review.json, native frames and decoded preview for seams and motion.")
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        cli.error(str(exc))
