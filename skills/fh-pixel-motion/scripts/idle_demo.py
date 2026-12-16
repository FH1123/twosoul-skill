"""Build two editable, original idle fixtures. Never substitute them for user art."""
import argparse
import json
from pathlib import Path
from PIL import Image
from courier import Pen, head, segment, GOLD, INK, DEEP, TAN, RED, TEAL, COLORS
from idle import Idle, export, pivot
from preview import save_gif


def example(out, tall=False):
    out.mkdir(parents=True, exist_ok=False)
    parts, art = {}, {}
    size = (112, 112)
    x, y = 60, 65 if tall else 71
    body = 26 if tall else 19
    neck = y-body
    cloth = COLORS["honey"] if tall else RED
    coat = COLORS["iris"] if tall else ('#753640','#bf5330','#ee8434','#ffce70')
    lag = {}

    def add(name, parent, pivot):
        parts[name] = dict(id=name, parent=parent, file=name+'.png', pivot=pivot)
        art[name] = Image.new('RGBA', size)
        return Pen(art[name])

    def strand(label, parent, point, dx, dy, radius, colors, lag_pair):
        p = add(label, parent, point)
        lag[label] = lag_pair
        end = point[0]+dx, point[1]+dy
        x0,y0 = point
        x1,y1 = end
        mid = (x0+x1)//2
        p.poly(INK,(x0+2,y0-radius),(mid,y1-radius-1),(x1-1,y1-radius+1),
               (x1-2,y1+radius+2),(mid,y1+radius),(x0+2,y0+radius))
        p.poly(colors[1],(x0,y0-radius+1),(mid,y1-radius),(x1,y1-radius+2),
               (x1-1,y1+radius),(mid,y1+radius-1),(x0+1,y0+radius-1))
        p.line(colors[2],(x0,y0-radius+1),(mid,y1-radius+1),2)
        p.line(colors[3],(mid,y1-radius+1),(mid-3,y1-radius+2))
        return end

    edge = (x-5,neck+2)
    start = strand('wrap','chest',edge,-14,6,4,cloth,[7,.65])
    start = strand('tail','wrap',start,-14,1,3,cloth,[6,1.6])
    strand('tip','tail',start,-10,5,2,cloth,[8,2.45])
    p = add('hem','hips',(x-5,y-3))
    lag['hem'] = [3,.95]
    p = Pen(art['hem'],x,y)
    length = 21 if tall else 9
    p.poly(INK,(-7,-6),(6,-4),(3,length-5),(-11,length),(-21,length-1),(-14,6))
    p.poly(coat[0],(-6,-4),(4,-2),(2,length-6),(-10,length-2),(-19,length-2),(-12,7))
    p.poly(coat[1],(-6,-3),(-2,3),(-12,length-3),(-17,length-2))
    p.line(coat[3],(-18,length-3),(-11,length-4))
    legs, arms = [], []
    for far in (True,False):
        suffix = 'F' if far else 'N'
        side = 1 if far else -1
        hip = (x+side*3,y)
        ankle = (x+side*(11 if tall else 9),98)
        knee = (x+(12 if tall else 10) if far else x-1, (y+98)//2)
        a,b,c = [z+suffix for z in ('thigh','shin','shoe')]
        legs.insert(0,[a,b,c])
        p = add(a,'hips',hip)
        shade, light = ('#27213b','#3e3554') if far else ('#29365a','#41567d')
        segment(p,hip,knee,6,shade,light)
        p.line(light,(knee[0]+2,knee[1]-2),(knee[0]-3,knee[1]-3),2)
        p = add(b,a,knee)
        segment(p,knee,ankle,4,DEEP,'#753e39' if far else TAN)
        p.dot(shade,knee,4)
        p.line(light,(knee[0]-2,knee[1]-1),(knee[0]+2,knee[1]-2),2)
        for i in (5,8):
            p.line(TAN if far else GOLD,(knee[0]-4,knee[1]+i),(knee[0]+2,knee[1]+i-1))
        add(c,b,ankle)
        p = Pen(art[c],*ankle)
        p.poly(INK,(-5,-3),(3,-4),(5,0),(9,1),(10,3),(10,5),(-5,5))
        p.poly('#73394a' if far else TAN,(-4,-2),(2,-3),(3,1),(8,2),(8,3),(-4,3))
        p.box(DEEP,-4,2,2,3)
        p.line(TAN if far else GOLD,(4,1),(7,2))
        p.line(DEEP,(-4,-2),(3,-1),2)
        p.line(TAN if far else GOLD,(-3,-2),(1,-1))

    def arm(far):
        a,b,c = [z+('F' if far else 'N') for z in ('arm','elbow','hand')]
        arms.insert(0,[a,b,c])
        shoulder = x+(9 if far else -3),neck+6
        elbow = x+(13 if far else -7),y-6
        wrist = x+(15 if far else -4), y+(7 if tall else 4)
        p = add(a,'chest',shoulder)
        segment(p,shoulder,elbow,5,coat[0 if far else 1],coat[1 if far else 2])
        p.dot(coat[1 if far else 2],shoulder,4)
        p.line(coat[3],(shoulder[0]-3,shoulder[1]),(shoulder[0],shoulder[1]-3),2)
        p = add(b,a,elbow)
        segment(p,elbow,wrist,4,DEEP,'#7e3f3e' if far else TAN)
        p.line(TAN if far else GOLD,(wrist[0]-3,wrist[1]-4),(wrist[0]+3,wrist[1]-5),2)
        p = add(c,b,wrist)
        p.dot(INK,wrist,4)
        p.dot('#763849' if far else '#ac5537',wrist,3)
        p.line(TAN if far else '#ffac64',(wrist[0]-2,wrist[1]-1),(wrist[0]+1,wrist[1]-1),2)

    arm(True)
    add('hips',None,(x,y))
    p = Pen(art['hips'],x,y)
    p.poly(INK,(-9,-6),(8,-5),(10,3),(5,7),(-6,6),(-11,2))
    p.box('#273759',-7,-4,7,3)
    add('chest','hips',(x,y-3))
    p = Pen(art['chest'],x,y)
    p.poly(INK,(-10,-2),(-7,-body+1),(6,-body-3),(12,-body+3),(10,-4),(7,1),(-8,1))
    p.poly(coat[1],(-8,-2),(-6,-body+2),(6,-body),(10,-body+4),(8,-3),(6,-1))
    p.poly(coat[2],(-2,-body+2),(8,-body+4),(9,-12),(6,-6),(1,-6))
    p.line(coat[3],(6,-body+7),(7,-body+10),2)
    p.line(DEEP,(-6,-body+3),(8,-5),3)
    p.line(TAN,(-6,-body+2),(8,-6))
    p.box(INK,-9,-5,9,0)
    p.box(TAN,-8,-4,8,-2)
    p.box(GOLD,4,-5,8,-1)
    p.box(DEEP,5,-4,7,-2)
    add('pack','chest',(x-6,neck+6))
    p = Pen(art['pack'],x-12,neck+7,.12)
    p.box(INK,-7,-7,5,7)
    p.box('#87403d',-6,-6,4,6)
    p.box(TAN,-6,-4,4,4)
    p.box('#ffca72',-6,-5,4,0)
    p.line(TAN,(-6,-4),(-1,-1))
    p.line(TAN,(-1,-1),(4,-4))
    p.box(DEEP,-2,-1,0,4)
    p.box(GOLD,-2,0,0,1)
    add('head','chest',(x+3,neck+1))
    if tall:
        p = Pen(art['head'],x+3,neck)
        p.poly(INK,(-14,-3),(-12,-15),(-7,-22),(1,-25),(11,-21),(16,-12),(11,-9),(12,1),(-6,4))
        p.poly('#443754',(-12,-4),(-10,-15),(-6,-21),(2,-23),(10,-19),(13,-13),(4,-12),(-2,0))
        p.poly('#71618a',(-9,-16),(-5,-21),(1,-22),(9,-19),(11,-14),(6,-17),(-2,-18))
        p.line('#c6acbc',(-6,-20),(0,-22))
        p.poly(INK,(-4,0),(0,-11),(7,-15),(13,-12),(10,-11),(9,-2),(5,1))
        p.line('#55cec7',(4,-7),(10,-9),2)
        p.line('#acfff2',(7,-7),(8,-8))
        p.line('#927396',(-9,-3),(-5,-11),2)
        p.line('#b99caa',(-6,-11),(-1,-15))
    else:
        head(art['head'],x+5,neck-10,TEAL)
    add('collar','chest',(x+2,neck+2))
    p = Pen(art['collar'],x,neck)
    p.poly(INK,(-9,-3),(6,0),(13,-1),(11,6),(6,7),(-8,4))
    p.poly(cloth[1],(-8,-2),(5,1),(11,0),(10,5),(5,6),(-7,3))
    p.line(cloth[2],(-6,-1),(6,3),3)
    p.line(cloth[3],(5,3),(10,2))
    p.dot(cloth[0],(-6,1),3)
    p.dot(cloth[2],(-6,0),2)
    arm(False)
    reference = Image.new('RGBA',size)
    for name, im in art.items():
        reference.alpha_composite(im)
        im.save(out/parts[name]['file'])
    reference.save(out/'stand.png')
    cfg = dict(version='traveller' if tall else 'courier', view='side', facing='right',
               reference='stand.png', reference_mode='exact', parts=list(parts.values()),
               idle=dict(body=['hips','chest','head'], legs=legs, arms=arms, lag=lag,
                         face_box=[65,29,75,35] if tall else [66,43,76,50]),
               tests={'fold':{'angles':{'elbowN':-42,'armN':10}},
                      'reach':{'angles':{'elbowN':-10,'armN':-42}}})
    path = out/'rig.json'
    path.write_text(json.dumps(cfg,indent=2),encoding='utf8')
    return path


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--out',type=Path,required=True)
    folder = cli.parse_args().out
    if folder.exists():
        cli.error('Choose a new directory')
    cycles = []
    colors = []
    origins = []
    for tall, name in enumerate(('courier','traveller')):
        path = example(folder/name, bool(tall))
        rig = Idle(path)
        origins.append(pivot(rig))
        colors.extend(rig.face_colors)
        cycles.append(export(path, path.parent/'motion'))
    origin = origins[0]
    if origin != origins[1]:
        raise ValueError("Demo rigs need a common foot pivot")
    save_gif(folder/'idle.gif',cycles,50,origin,colors)
    save_gif(folder/'slow.gif',cycles,100,origin,colors)
