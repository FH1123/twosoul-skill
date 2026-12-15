"""Compare up to three native pixel animations in a shared side-view scene."""
import argparse
from math import lcm
from pathlib import Path
from random import Random

from PIL import Image, ImageDraw

def valley():
    sky = Image.new("RGBA", (480,270))
    draw = ImageDraw.Draw(sky)
    rng = Random(26)
    for y,col in [(0,"#559ac1"),(28,"#73b4d0"),(57,"#9cd1dc"),(85,"#c4e0d8"),
                  (106,"#f9e4bc"),(124,"#ffcf9e")]:
        draw.rectangle((0,y,479,269),col)
    draw.ellipse((213,40,267,94),"#fff5c8")
    for cx,cy,size in [(62,50,77),(392,68,74),(180,76,78),(332,35,42),(16,92,85),(465,107,71)]:
        for _ in range(13):
            x = cx+rng.randrange(-size,size)
            n = rng.randrange(7,26)
            dy = rng.randrange(0,9)
            draw.rectangle((x-n,cy+dy,x+n,cy+dy+2),"#ffedce")
    for x,y in [(188,34),(198,29),(282,65),(288,61)]:
        draw.line([(x-3,y),(x,y+2),(x+3,y)],"#346081")
    for i,(x,y,l,r) in enumerate([(34,96,80,91),(190,74,99,80),(317,94,91,75),
                                    (429,78,83,106),(242,108,118,125)]):
        draw.polygon([(x-l,171),(x-14,y+14),(x,y),(x+r,171)],"#8da8be")
        draw.polygon([(x,y),(x+4,y+21),(x-3,y+37),(x+12,y+32),(x+33,171),(x+r,171)],"#6989a6")
        draw.polygon([(x-25,y+24),(x,y),(x+19,y+18),(x+6,y+12),(x+10,y+24),
                      (x-3,y+10),(x-19,y+28),(x-13,y+16)],"#fff3d4")
    draw.rectangle((0,150,479,214),"#619cac")
    for _ in range(130):
        x,y=rng.randrange(480),rng.randrange(150,210)
        draw.line((x,y,x+rng.randrange(6,34),y),"#8dc8c5" if y%2 else "#54839d")
    def pine(x,y,h,col):
        draw.rectangle((x-1,y-h+3,x+1,y),col)
        for i in range(5):
            width = max(1,h*(i+3)//36)
            top = y-h+i*h//7
            draw.polygon([(x-width,top+h//4),(x,top),(x+width,top+h//4)],col)
    for x in range(-8,495,4):
        y = 158+min(x,480-x)//7
        pine(x,y,rng.randint(10,35),"#356f7d")
        draw.rectangle((x-2,y-4,x+2,215),"#356f7d")
    for x in (20,456):
        for j in range(19):
            px = x+rng.randint(-39,39)
            pine(px,211,rng.randint(40,100)-abs(px-x)//2,"#245269")
    for x,h in [(-2,190),(34,122),(476,183),(454,148)]:
        pine(x,214,h,"#19334d")
    for y,c in [(209,"#2c5f5e"),(214,"#699652"),(219,"#cfd877"),(221,"#ffdc87"),
                (227,"#b57a52"),(230,"#694753"),(236,"#382e46"),(251,"#23243a")]:
        draw.rectangle((0,y,479,269),c)
    for _ in range(200):
        x=rng.randrange(480)
        if min(abs(x-119),abs(x-359))>32:
            h=rng.randint(1,10)
            draw.line((x,215,x+3,215-h),rng.choice(["#528555","#87b654","#b1cc61"]))
            if h==10:
                draw.rectangle((x+2,205,x+4,207),"#ffd879")
        y=rng.randint(223,227)
        draw.line((x,y,x+7,y),"#d99958")
    for _ in range(56):
        x,y=rng.randrange(480),rng.randrange(232,266)
        draw.line((x,y,x+rng.randrange(2,16),y),"#574055" if y<251 else "#37304a",2)
    return sky.convert("RGB")


def repeat_loops(sequences):
    """Repeat whole cycles on a common tick, without stretching individual poses."""
    if not 1 <= len(sequences) <= 3 or not all(sequences):
        raise ValueError("Supply one to three nonempty loops")
    period = lcm(*(len(s) for s in sequences))
    if period > 600:
        raise ValueError("Common loop exceeds 600 ticks. Use a shorter comparison clip")
    return [s * (period // len(s)) for s in sequences]


def layout(sequences, pivot, background=None, ground_y=None):
    """Use one fixed origin for the whole cycle, including airborne frames."""
    if len(sequences) not in (1, 2, 3) or not sequences[0] or len({len(s) for s in sequences}) != 1:
        raise ValueError("Supply one to three nonempty cycles of equal length")
    size = sequences[0][0].size
    boxes = []
    for cycle in sequences:
        for frame in cycle:
            if frame.size != size or frame.mode != "RGBA" or not frame.getbbox():
                raise ValueError("Use nonempty RGBA frames on the same canvas")
            boxes.append(frame.getbbox())
    px, py = pivot
    if not (0 <= px <= size[0] and 0 <= py <= size[1]):
        raise ValueError("Keep the pivot on the frame canvas")
    reach = max(max(px-l, r-px) for l,t,r,b in boxes)
    above = max(py-t for l,t,r,b in boxes)
    below = max(b-py for l,t,r,b in boxes)
    if background is None:
        if ground_y is not None:
            raise ValueError("Use --ground-y with --background")
        # Widen the camera for tall characters or far-reaching poses. Never resize the art.
        units = max(30, (above*3+8)//9, (reach+4)//3, below+2)
        if len(sequences) == 3:
            units = max(units, (6*(reach+4)+15)//16)
        bg = valley().resize((16*units,9*units), Image.Resampling.NEAREST)
        ground_y = round(221*units/30)
    else:
        if ground_y is None:
            raise ValueError("Specify --ground-y for the project background")
        with Image.open(background) as src:
            if src.width <= src.height or src.is_animated or src.convert("RGBA").getchannel("A").getextrema() != (255,255):
                raise ValueError("Expected an opaque landscape background")
            bg = src.convert("RGB")
    count = len(sequences)
    xs = [(2*i+1)*bg.width//(2*count) for i in range(count)]
    if (not 0 < ground_y < bg.height or above >= ground_y or ground_y+below >= bg.height
            or reach >= xs[0]):
        raise ValueError("Clipped or overlapping actors. Check the camera and pivot")
    if background is None:
        draw = ImageDraw.Draw(bg)
        scale = bg.width/480
        radius = min(round(26*scale), max(3,above//3))
        for x in xs:
            draw.ellipse((x-radius,ground_y-3,x+radius,ground_y+1),"#614455")
    if len(xs)>1:
        draw = ImageDraw.Draw(bg)
        k = max(1,round(bg.height/135))
        y = bg.height-14*k
        if y-2*k > ground_y+below+2 and xs[0] > 5*k:
            for x,rows in zip(xs, [("01110","10001","11111","10001","10001"),
                                   ("11110","10001","11110","10001","11110"),
                                   ("01111","10000","10000","10000","01111")]):
                draw.rectangle((x-5*k,y-2*k,x+5*k,y+7*k),"#191f34",outline="#c59158")
                for j,row in enumerate(rows):
                    for i,ch in enumerate(row):
                        if ch=="1":
                            a,b=x-5*k//2+i*k,y+j*k
                            draw.rectangle((a,b,a+k-1,b+k-1),"#ffdf98")
    return bg, [(x-px,ground_y-py) for x in xs]


def save_gif(path, sequences, tick_ms, pivot, face_colors=(), background=None,
             ground_y=None, scroll=0):
    if tick_ms < 10 or tick_ms % 10:
        raise ValueError("GIF durations require positive 10 ms steps")
    bg, offsets = layout(sequences,pivot,background,ground_y)
    # Quantize the static environment once. Give the moving sprites most of the palette.
    fixed = list(dict.fromkeys(face_colors))[:128]
    swatches = bg.quantize(colors=48).getpalette()[:144]
    sprites = [frame for cycle in sequences for frame in cycle]
    w,h = sprites[0].size
    sheet = Image.new("RGB",(w,h*len(sprites)))
    for i,frame in enumerate(sprites):
        sheet.paste(frame,(0,h*i),frame.getchannel("A"))
    slots = 256-len(fixed)-len(swatches)//3
    colors = sheet.quantize(colors=slots).getpalette()[:slots*3]
    palette = Image.new("P",(1,1))
    palette.putpalette([c for rgb in fixed for c in rgb]+swatches+colors)
    stage = bg.quantize(palette=palette,dither=Image.Dither.NONE)
    indices = {rgb:i for i,rgb in enumerate(fixed)}
    frames = []
    for n,actors in enumerate(zip(*sequences)):
        scene = stage.copy()
        if scroll:
            # Courier route only. Tile the road by exactly one stride per loop.
            period = scroll * len(sequences[0])
            road = stage.crop((0,223,period,stage.height))
            for x in range(-n*scroll,stage.width,period):
                scene.paste(road,(x,223))
        for actor,origin in zip(actors,offsets):
            rgb = actor.convert("RGB")
            indexed = rgb.quantize(palette=palette,dither=Image.Dither.NONE)
            if fixed:
                data = rgb.get_flattened_data() if hasattr(rgb,"get_flattened_data") else rgb.getdata()
                indexed.putdata([indices.get(c,i) for c,i in zip(data,indexed.tobytes())])
            scene.paste(indexed,origin,actor.getchannel("A"))
        frames.append(scene)
    frames[0].save(path,save_all=True,append_images=frames[1:],duration=tick_ms,
                   loop=0,optimize=False,disposal=1)
    return offsets


def save_webp(path, sequences, fps, pivot, background=None, ground_y=None):
    if not 1 <= fps <= 90:
        raise ValueError("Choose 1 to 90 fps for WebP playback")
    bg, offsets = layout(sequences,pivot,background,ground_y)
    frames = []
    for actors in zip(*sequences):
        scene = bg.copy()
        for actor,origin in zip(actors,offsets):
            scene.paste(actor,origin,actor.getchannel("A"))
        frames.append(scene)
    times = [round(i*1000/fps) for i in range(len(frames)+1)]
    durations = [b-a for a,b in zip(times,times[1:])]
    frames[0].save(path,save_all=True,append_images=frames[1:],duration=durations,
                   loop=0,lossless=True,method=2)


def read_frames(folder):
    paths = sorted(folder.glob("*.png"),key=lambda p:int(p.stem))
    ids = [int(p.stem) for p in paths]
    if not ids or ids != list(range(ids[0],ids[0]+len(ids))):
        raise ValueError("Use consecutively numbered PNGs")
    frames = []
    for path in paths:
        with Image.open(path) as src:
            frame = src.convert("RGBA")
            if frame.getchannel("A").getextrema() != (0,255):
                raise ValueError("Supply transparent sprites, without the background")
            frames.append(frame)
    return frames


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("frames",type=Path)
    cli.add_argument("--second",type=Path)
    cli.add_argument("--third",type=Path)
    cli.add_argument("--repeat-loops",action="store_true",help="Repeat complete loops to a shared end time")
    cli.add_argument("--pivot",type=int,nargs=2,required=True,metavar=("X","Y"))
    timing = cli.add_mutually_exclusive_group(required=True)
    timing.add_argument("--tick-ms",type=int,help="GIF, in multiples of 10 ms")
    timing.add_argument("--fps",type=int,help="WebP frame rate")
    cli.add_argument("--background",type=Path)
    cli.add_argument("--ground-y",type=int)
    cli.add_argument("--out",type=Path,required=True)
    args = cli.parse_args()
    ext = ".gif" if args.fps is None else ".webp"
    if args.out.exists() or args.out.suffix.lower() != ext:
        cli.error(f"Choose a new {ext} path")
    if args.third and not args.second:
        cli.error("--third requires --second")
    try:
        cycles = [read_frames(args.frames)]
        if args.second:
            cycles.append(read_frames(args.second))
        if args.third:
            cycles.append(read_frames(args.third))
        if args.repeat_loops:
            cycles = repeat_loops(cycles)
        if args.fps is None:
            save_gif(args.out,cycles,args.tick_ms,args.pivot,background=args.background,ground_y=args.ground_y)
        else:
            save_webp(args.out,cycles,args.fps,args.pivot,args.background,args.ground_y)
    except (ValueError,OSError) as exc:
        cli.error(str(exc))
