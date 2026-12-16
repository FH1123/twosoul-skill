"""Inspect signed joint angles in transformed screen coordinates before rounding."""
import argparse
import json
from math import atan2, degrees, isfinite
from pathlib import Path


def wrap(angle):
    return (angle + 180) % 360 - 180


def heading(a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    if dx == dy == 0:
        raise ValueError("Coincident joint landmarks: check the projected chain")
    return degrees(atan2(dy, dx))


def sample(points, chains):
    """Each chain is three named points, e.g. hip, knee, ankle."""
    if not isinstance(chains, dict) or not chains or not isinstance(points, dict):
        raise ValueError("Expected named chains and points")
    angles = {}
    for name, keys in chains.items():
        if not isinstance(keys, (list, tuple)) or len(keys) != 3:
            raise ValueError(f"{name}: use three landmarks")
        for key in keys:
            p = points.get(key)
            if not isinstance(p, (list, tuple)) or len(p) < 2 or not all(
                    type(v) in (float, int) and isfinite(v) for v in p[:2]):
                raise ValueError(f"{name}: invalid point {key}")
        a, b, c = (points[k] for k in keys)
        angles[name] = wrap(heading(b, c) - heading(a, b))
    return angles


def review(samples, durations_ms, loop, ranges=None):
    """Flag discontinuities for review, never auto-smooth a deliberate impact."""
    n = len(samples)
    if (n < 3 or type(loop) is not bool or len(durations_ms) != n or
            any(type(t) not in (float, int) or not isfinite(t) or t <= 0 for t in durations_ms)):
        raise ValueError("Need 3+ poses, one positive duration per frame and explicit loop")
    if any(not isinstance(row, dict) or not row or row.keys() != samples[0].keys()
           or not all(type(v) in (int, float) and isfinite(v) for v in row.values())
           for row in samples):
        raise ValueError("Every frame needs the same finite joint angles")
    if ranges is None:
        ranges = {}
    if not isinstance(ranges, dict) or not ranges.keys() <= samples[0].keys():
        raise ValueError("Unknown joint in ranges")
    flags = []
    for name, span in ranges.items():
        if (not isinstance(span, list) or len(span) != 2 or
                not all(type(v) in (float, int) for v in span) or not -180 <= span[0] <= span[1] <= 180):
            raise ValueError(f"{name}: invalid signed range")
        for i, pose in enumerate(samples):
            if not span[0]-1e-6 <= pose[name] <= span[1]+1e-6:
                raise ValueError(f"Frame {i+1}: {name} direction {pose[name]:.1f} outside {span}")
    for joint in samples[0]:
        steps = [wrap(samples[(i+1) % n][joint] - samples[i][joint])
                 for i in range(n if loop else n-1)]
        rates = [1000*d/t for d,t in zip(steps, durations_ms)]
        for i, speed in enumerate(rates):
            if i == 0 and not loop:
                continue
            prev = rates[i-1]
            # Ignore tiny pixel oscillations. Compare the two intervals around
            # this pose, with the final frame's own duration at the seam.
            if max(abs(steps[i-1]), abs(steps[i])) < 5 or abs(speed-prev) < 240:
                continue
            kind = ("reversal" if speed*prev < 0 else
                    "hold_then_jump" if abs(steps[i-1]) < .5 else
                    "abrupt_stop" if abs(steps[i]) < .5 else "speed_change")
            flags.append(dict(joint=joint, frames=[(i-1)%n+1,i+1,(i+1)%n+1],
                              kind=kind, deg_per_sec=[round(prev,2),round(speed,2)]))
    return dict(angles_deg=samples, durations_ms=durations_ms, loop=loop, checked_ranges=ranges,
                review=flags, visual_review_required=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("motion", type=Path)
    args = parser.parse_args()
    try:
        data = json.loads(args.motion.read_text(encoding="utf-8-sig"))
        samples = [sample(frame, data["chains"]) for frame in data["frames"]]
        print(json.dumps(review(samples, data["durations_ms"], data["loop"], data.get("ranges"))))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.error(str(exc))
