"""Render a 16-frame pixel courier run. Requires Python 3.10+ and Pillow."""
import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image
from courier import COLORS, GROUND, N, ROOT, SIZE, body, cloth
from preview import save_gif


def frames(layers, wind, scarf):
    result = []
    for i,actor in enumerate(layers):
        frame = Image.alpha_composite(cloth(i,wind,scarf), actor)
        left,top,right,bottom = frame.getbbox()
        if not (left > 0 and top > 0 and right < SIZE[0] and bottom <= GROUND+1):
            raise ValueError(f'Frame {i} outside safe area')
        if (bottom == GROUND+1) != (i%8 < 5):
            raise ValueError(f'Unexpected ground contact in frame {i}')
        result.append(frame)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,required=True,help='A new output directory')
    parser.add_argument('--wind',type=int,choices=range(11),default=2)
    parser.add_argument('--from-wind',type=int,choices=range(11),help='Add side-by-side preview')
    parser.add_argument('--tick-ms',type=int,choices=range(30,101,10),default=40)
    parser.add_argument('--scarf',choices=COLORS,default='poppy')
    head = parser.add_mutually_exclusive_group()
    head.add_argument('--hat',choices=COLORS)
    head.add_argument('--head',type=Path,help='Transparent side-view PNG, up to 40 x 30 px')
    args = parser.parse_args()
    if args.out.exists():
        parser.error('Output exists. Choose a new directory.')
    if args.from_wind == args.wind:
        parser.error('Comparison requires two different wind values.')
    custom = None
    if args.head:
        with Image.open(args.head) as src:
            if src.format != 'PNG' or src.width>40 or src.height>30 or src.is_animated:
                parser.error('Expected a single PNG up to 40 x 30 px.')
            custom = src.convert('RGBA')
            if custom.getchannel('A').getextrema() != (0,255):
                parser.error('Head needs transparent and opaque pixels.')
    scarf = COLORS[args.scarf]
    hat = COLORS[args.hat or 'mint']
    layers = [body(i,hat,scarf,custom) for i in range(N)]
    cycle = frames(layers,args.wind,scarf)
    out = args.out
    out.mkdir(parents=True,exist_ok=False)
    (out/'frames').mkdir()
    if custom is not None:
        custom.save(out/'head.png')
    w,h = SIZE
    atlas = Image.new('RGBA',(4*w,4*h))
    for i,frame in enumerate(cycle):
        frame.save(out/'frames'/f'{i:02}.png')
        atlas.paste(frame, (w*(i%4),h*(i//4)))
    atlas.save(out/'run.png')
    save_gif(out/'run.gif',[cycle],args.tick_ms,(ROOT,GROUND+1),scroll=5)
    if args.from_wind is not None:
        original = frames(layers,args.from_wind,scarf)
        save_gif(out/'compare.gif',[original,cycle],args.tick_ms,(ROOT,GROUND+1),scroll=5)
    config = dict(wind=args.wind,from_wind=args.from_wind,scarf=args.scarf,
                  hat=None if custom else (args.hat or 'mint'),
                  head='head.png' if custom else None,tick_ms=args.tick_ms)
    info = dict(config=config,frame_size=SIZE,grid=[4,4],count=N,
                order='row-major, top-left',pivot_px_from_top_left=[ROOT,GROUND+1],
                delta_x_per_tick=5,contact_frames=[i for i in range(N) if i%8<5],
                body_sha256=hashlib.sha256(b''.join(f.tobytes() for f in layers)).hexdigest())
    (out/'run.json').write_text(json.dumps(info,indent=2)+'\n',encoding='utf8')
    print(f'{out.resolve()} | {N} frames | {N*args.tick_ms} ms | {w} x {h} px')


if __name__ == '__main__':
    main()
