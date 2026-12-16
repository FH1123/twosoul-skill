"""Per-character hand swaps and screen-space wrist checks for native sprites."""
from math import degrees
from joint_motion import heading, wrap
from PIL import ImageChops, ImageFilter


def require(ok, message):
    if not ok:
        raise ValueError(message)


def validate(hand, tag, spec, layer, pivot):
    palm = spec.get("palm")
    limit = spec.get("max_bend")
    require(isinstance(tag, str) and tag.strip() and isinstance(palm, list) and len(palm)==2
            and all(type(a) is int and 0 <= a < b for a,b in zip(palm,layer.size))
            and tuple(palm) != tuple(pivot) and layer.getpixel(tuple(palm))[3] >= 128,
            f"{hand}/{tag}: mark a visible palm pixel beyond the wrist")
    require(type(limit) in (int,float) and 0 <= limit <= 180,
            f"{hand}/{tag}: set a pose-specific max_bend in degrees")
    if "bend_range" in spec:
        span = spec["bend_range"]
        require(isinstance(span, list) and len(span) == 2 and
                all(type(v) in (int,float) for v in span) and -limit <= span[0] <= span[1] <= limit,
                f"{hand}/{tag}: set signed bend_range within max_bend")


def load_hands(data, nodes, folder, canvas, load_image):
    library = data.get("hands", {})
    require(isinstance(library, dict), "Expected hands keyed by wrist layer")
    for hand, cfg in library.items():
        require(hand in nodes and isinstance(cfg, dict) and nodes[hand]["parent"]
                and hand in data.get("structure", {}).get("joints", {}),
                f"{hand}: require a wrist joint linked to the forearm")
        node = nodes[hand]
        clear = cfg.get("clear_of", [])
        require(isinstance(clear,list) and all(k in nodes and k!=hand for k in clear),
                f"{hand}: invalid clear_of layers")
        styles = cfg.get("variants", {})
        require(isinstance(styles,dict) and cfg.get("style") not in styles,
                f"{hand}: invalid or repeated hand variant")
        node["_hand"] = cfg
        seen = set()
        for tag, item in [(cfg.get("style"), cfg), *styles.items()]:
            if item is cfg:
                art = node["image"]
            else:
                require(isinstance(item, dict) and isinstance(item.get("file"), str),
                        f"{hand}/{tag}: specify a hand layer file")
                art = load_image(folder, item["file"], canvas)
                item["image"] = art
                require(art.getchannel("A").getextrema()[0] == 0, f"{hand}: need transparent hand")
            validate(hand, tag, item, art, node["pivot"])
            crop = art.crop(art.getbbox()).convert("RGBa")
            stamp = crop.size, crop.tobytes()
            require(stamp not in seen, f"{hand}: duplicate hand art for {tag}")
            seen.add(stamp)


def select_hands(nodes, choices):
    """Return a pose-local mapping; keep rest, parents, pivots and draw order."""
    require(isinstance(choices, dict), "Expected hand_styles keyed by wrist layer")
    selected = nodes.copy()
    for hand, style in choices.items():
        cfg = nodes.get(hand, {}).get("_hand")
        require(cfg and isinstance(style, str), f"Unknown hand {hand}")
        if style == cfg["style"]:
            continue
        item = cfg.get("variants", {}).get(style)
        require(item, f"Unknown hand style {hand}/{style}")
        require(not any(n["parent"] == hand for n in nodes.values()),
                f"{hand}: check attachments before swapping free hands")
        selected[hand] = {**nodes[hand], "image":item["image"], "file":item["file"],
                          "_hand":{**cfg, "palm":item["palm"], "max_bend":item["max_bend"],
                                   "bend_range":item.get("bend_range"), "style":style}}
    return selected


def check_hands(nodes, masks, points, label, angles=None):
    evidence = {}
    for hand,node in nodes.items():
        cfg = node.get("_hand")
        if cfg is None:
            continue
        parent = node["parent"]
        x,y = node["pivot"]
        ex,ey = nodes[parent]["pivot"]
        px,py = cfg["palm"]
        require((x,y) != (ex,ey), f"{hand}: elbow and wrist coincide")
        if angles is None:
            delta = degrees(points[hand][2]-points[parent][2])
        else:
            delta = angles.get(hand,0)
        signed = wrap(heading((x,y),(px,py)) - heading((ex,ey),(x,y)) + delta)
        bend = abs(signed)
        require(bend <= cfg["max_bend"]+1e-6,
                f"{label}: {hand}/{cfg['style']} wrist bend {bend:.1f} exceeds planned limit")
        span = cfg.get("bend_range")
        if span:
            require(span[0]-1e-6 <= signed <= span[1]+1e-6,
                    f"{label}: {hand}/{cfg['style']} wrist direction {signed:.1f} outside {span}")
        if cfg.get("clear_of"):
            # A one-pixel gap is required only for explicitly separated silhouettes.
            expanded = masks[hand].filter(ImageFilter.MaxFilter(3))
            for other in cfg["clear_of"]:
                require(not ImageChops.darker(expanded, masks[other]).getbbox(),
                        f"{label}: {hand} touches {other}, check silhouette")
        evidence[hand] = dict(style=cfg["style"], bend=round(bend,2),
                              signed_deg=round(signed,3), direction_checked=bool(span))
    return evidence
