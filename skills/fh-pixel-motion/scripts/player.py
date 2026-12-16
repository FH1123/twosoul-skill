"""Export a self-contained player from finished, synchronized RGB scene frames."""
import base64
import io
import json
from pathlib import Path
import wave

from PIL import ImageChops


def _png(image):
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _patch(base, frame):
    if base.size != frame.size or frame.mode != "RGB":
        raise ValueError("Use aligned, opaque RGB scene frames")
    box = ImageChops.difference(base, frame).getbbox()
    if not box:
        return None
    r, g, b = ImageChops.difference(base.crop(box), frame.crop(box)).split()
    tile = frame.crop(box)
    tile.putalpha(ImageChops.lighter(ImageChops.lighter(r,g), b).point([0]+[255]*255))
    tile.paste((0,0,0,0), (0,0,*tile.size), ImageChops.invert(tile.getchannel("A")))
    return [box[0],box[1],_png(tile)]


def _track(path, duration):
    with wave.open(str(path), "rb") as src:
        rate, channels = src.getframerate(), src.getnchannels()
        count = round(rate*duration/1000)
        if src.getsampwidth()!=2 or channels not in (1,2) or src.getnframes()>count:
            raise ValueError("Supply mono/stereo 16-bit PCM of at most one loop")
        data = src.readframes(src.getnframes())
        if len(data)!=src.getnframes()*channels*2:
            raise ValueError("Incomplete PCM stream")
    buf = io.BytesIO()
    with wave.open(buf,"wb") as dst:
        dst.setparams((channels,2,rate,count,"NONE","NONE"))
        dst.writeframes(data.ljust(count*channels*2,b'\0'))
    return "data:audio/wav;base64,"+base64.b64encode(buf.getvalue()).decode("ascii")


def write_player(path, title, scenes, tick_ms, *, effects=None, shake=None,
                 audio=None, label="环境效果"):
    """effects is the same scene with particles. Shake applies to both layers."""
    n=len(scenes)
    if not n or type(tick_ms) is not int or tick_ms<=0:
        raise ValueError("A nonempty sequence and positive integer frame time are required")
    base=scenes[0]
    if effects is not None and len(effects)!=n:
        raise ValueError("Effects must follow the scene timeline")
    if shake is not None and (len(shake)!=n or any(
            type(d) is not int or abs(d)>=base.height for d in shake)):
        raise ValueError("Supply one integer camera offset per scene frame")
    payload=dict(title=title,label=label,tick=tick_ms,bg=_png(base),
                 frames=[_patch(base,f) for f in scenes],
                 fx=[_patch(a,b) for a,b in zip(scenes,effects)] if effects is not None else [],
                 offsets=list(shake) if shake is not None else [],
                 sound=_track(audio,n*tick_ms) if audio else None)
    template=Path(__file__).resolve().parents[1]/"assets"/"player.html"
    content=template.read_text(encoding="utf8").replace(
        "/*PLAYER_DATA*/",json.dumps(payload,separators=(',',':')).replace('<',r'\u003c'))
    with Path(path).open("x",encoding="utf8") as output:
        output.write(content)
