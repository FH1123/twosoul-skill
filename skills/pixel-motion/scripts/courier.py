"""Pixel courier. Draw at native resolution with separate cloth and body layers."""
from math import cos, sin, sqrt, hypot, tau
from PIL import Image, ImageDraw

SIZE = (112, 88)
ROOT, GROUND = 60, 79
N = 16
INK = '#211c38'
DEEP = '#392841'
TAN = '#b35836'
GOLD = '#ffb344'
LIGHT = '#fff2be'
TEAL = ('#153551', '#106771', '#1bab98', '#92edc7')
RED = ('#711f41', '#bb2443', '#f94b3f', '#ff9a59')
COLORS = {
    'poppy': RED,
    'honey': ('#853840', '#d76829', '#ffb62d', '#fff88a'),
    'iris': ('#412450', '#77399a', '#b466ed', '#ffbfea'),
    'mint': TEAL,
}


class Pen:
    def __init__(self, image, x=0, y=0, angle=0):
        self.draw = ImageDraw.Draw(image)
        self.x, self.y = x, y
        self.c, self.s = cos(angle), sin(angle)

    def point(self, x, y):
        return round(self.x+x*self.c-y*self.s), round(self.y+x*self.s+y*self.c)

    def poly(self, color, *pts):
        self.draw.polygon([self.point(x,y) for x,y in pts], color)

    def box(self, color, x, y, r, b):
        self.poly(color, (x,y),(r,y),(r,b),(x,b))

    def line(self, color, a, b, width=1):
        self.draw.line([self.point(*a),self.point(*b)], color, width)

    def dot(self, color, pt, r):
        x,y = self.point(*pt)
        self.draw.ellipse((x-r,y-r,x+r,y+r), color)


def head(im, x, y, hat):
    p = Pen(im,x,y)
    # Windswept locks, ear and cheek
    p.poly(INK, (-13,-1),(8,-4),(11,0),(11,6),(13,8),(11,9),(10,12),
           (6,13),(-4,13),(-10,10),(-16,11),(-14,7),(-19,6),(-15,3),(-17,0))
    p.poly('#743244',(-13,0),(5,0),(0,10),(-7,10),(-8,8),(-14,9),
           (-12,6),(-16,5),(-12,3))
    p.line(TAN,(-13,4),(-8,2),2)
    p.poly('#de7044',(-4,1),(9,0),(10,6),(11,8),(9,9),(9,11),(5,12),(-2,10))
    p.poly('#ffc17a',(2,4),(9,3),(9,7),(11,8),(9,8),(8,11),(2,11),(-1,8))
    p.box('#ffda91',4,8,9,9)
    p.box('#f07c51',1,8,4,9)
    p.box(INK,6,4,7,7)
    p.box(LIGHT,7,4,7,4)
    p.line(INK,(5,3),(8,2))
    p.line('#94373b',(7,10),(9,10))
    p.poly(DEEP,(-9,-1),(8,-2),(4,3),(1,4),(-1,8),(-3,5),(-8,6))
    p.poly(TAN,(-8,0),(4,0),(-1,3),(-3,2),(-5,4))
    p.dot(TAN,(-5,6),2)
    p.line('#ffb769',(-6,5),(-4,5))
    # Peaked cap with a brass wing badge and raised goggles
    a,b,c,d = hat
    p.poly(INK,(-15,1),(-16,-5),(-13,-11),(-7,-14),(3,-14),(9,-11),(12,-6),
           (12,-3),(17,-2),(16,0),(5,1),(-5,0),(-12,3))
    p.poly(b,(-14,0),(-15,-5),(-12,-10),(-7,-12),(3,-13),(9,-9),(10,-4),(1,-2))
    p.poly(c,(-14,-5),(-11,-10),(-6,-12),(2,-12),(7,-10),(-1,-9),(-7,-6))
    p.line(d,(-10,-10),(-5,-12))
    p.box(a,-14,-4,10,-1)
    p.line(TAN,(-14,-3),(0,-5),2)
    p.line(GOLD,(-13,-4),(0,-6))
    p.line(c,(0,-2),(15,-2),2)
    p.line(d,(8,-3),(13,-3))
    for i,j,r in [(8,-7,4),(1,-6,5)]:
        p.dot(INK,(i,j),r)
        p.dot(GOLD,(i,j),r-1)
        p.dot(a,(i,j),r-2)
        p.line('#61cfd2',(i-1,j+1),(i+1,j-1),2)
        p.line(LIGHT,(i-1,j-1),(i,j-2))
    p.poly(GOLD,(-14,-6),(-8,-5),(-6,-2),(-10,-2))
    p.line(LIGHT,(-13,-6),(-9,-5))


# Offsets of the ankle from the root and the roll of the boot.
# Contact moves five pixels per tick to match the travelling ground.
ANKLES = [(12,74,0),(7,74,0),(2,74,0),(-3,74,0),(-8,73,.12),
          (-13,69,.5),(-17,65,.95),(-20,60,1.17),(-21,56,1.27),
          (-19,55,1.29),(-14,58,1.2),(-7,62,.93),(1,65,.55),
          (9,66,.18),(16,67,-.18),(17,70,-.17)]
HIP = [51,53,54,53,51,49,48,49]


def segment(p, start, end, radius, shadow, light):
    dx,dy = end[0]-start[0],end[1]-start[1]
    length = max(1,hypot(dx,dy))
    nx,ny = dy/length,-dx/length
    for r,col in [(radius,INK),(radius-1,shadow)]:
        p.poly(col,*[(x+s*r*nx,y+s*r*ny) for (x,y),s in
                     [(start,-1),(start,1),(end,1),(end,-1)]])
        for pt in [start,end]:
            p.dot(col,pt,r)
    p.line(light,(start[0]+nx,start[1]+ny),(end[0]+nx,end[1]+ny),radius-1)


def leg(im, i, h, front):
    x,y,t = ANKLES[i]
    x += ROOT
    hip = ROOT+(1 if front else -1),h
    dx,dy = x-hip[0],y-h
    length = hypot(dx,dy)
    lift = sqrt(max(0,13.7**2-(length/2)**2))
    knee = (hip[0]+dx/2+dy*lift/length,h+dy/2-dx*lift/length)
    p = Pen(im)
    mid,hi = ('#274264','#406386') if front else ('#292544','#383659')
    segment(p,hip,knee,5,mid,hi)
    segment(p,knee,(x,y),4,DEEP,TAN if front else '#643446')
    p.dot(mid,knee,4)
    p.line(hi,(knee[0],knee[1]-2),(knee[0]+3,knee[1]),2)
    b = Pen(im,x,y,t)
    b.poly(INK,(-4,-4),(3,-4),(4,0),(8,1),(9,3),(9,5),(-4,5))
    b.poly(TAN if front else '#73394a',(-3,-3),(2,-3),(3,1),(7,2),(7,3),(-3,3))
    b.box(DEEP,-3,2,2,3)
    b.box(GOLD if front else TAN,-3,-3,3,-2)
    b.line('#ef9861' if front else TAN,(4,1),(7,2))


def arm(im, i, h, near):
    p = Pen(im)
    swing = cos(tau*(i-.5)/N)
    sx,sy = ROOT+(1 if near else 8),h-13
    ex,ey = sx-3+10*swing,sy+9-4*swing*swing
    hand = (ex+9-3*swing*swing,ey-2-7*swing)
    segment(p,(ex,ey),hand,4,TAN if near else DEEP,GOLD if near else TAN)
    p.dot(INK,hand,4)
    p.dot('#7c3d39' if near else DEEP,hand,3)
    p.line('#ef9e55' if near else TAN,(hand[0],hand[1]-2),(hand[0]+2,hand[1]-1))
    segment(p,(sx,sy),(ex,ey),5,'#d17a43' if near else '#944549',
            LIGHT if near else '#da8250')
    p.dot('#ffcd70' if near else TAN,(sx,sy),4)
    if near:
        p.line(LIGHT,(sx-2,sy-2),(sx+2,sy-3),2)


def body(i, hat, scarf, custom=None):
    im = Image.new('RGBA',SIZE)
    h = HIP[i%8]
    leg(im,(i+8)%N,h,False)
    arm(im,i,h,False)
    leg(im,i,h,True)
    p = Pen(im,ROOT,h)
    p.poly(INK,(-9,1),(-5,-15),(4,-21),(11,-18),(11,-7),(8,2),(-1,4))
    p.poly('#cf6832',(-7,0),(-3,-15),(6,-19),(10,-16),(9,-6),(6,1),(-2,2))
    p.poly('#ffbb49',(0,-11),(7,-17),(10,-14),(8,-6),(6,-2),(3,-5))
    p.line(LIGHT,(8,-13),(9,-9),2)
    p.line(DEEP,(-6,-5),(8,-4),4)
    p.box(GOLD,5,-6,7,-4)
    p.line(TEAL[0],(-6,0),(6,1),2)
    # Bouncing mailbag, envelope flap and buckle
    bag = Pen(im,ROOT-9,h-14+(1 if i%8 in (2,3,4) else 0),.23)
    bag.box(INK,-8,-8,5,7)
    bag.box('#8b4040',-7,-7,4,6)
    bag.box(TAN,-6,-5,3,4)
    bag.box('#ffdb8d',-7,-6,3,0)
    bag.line('#bc6741',(-7,-5),(-2,-2))
    bag.line('#bc6741',(-2,-2),(3,-5))
    bag.box(DEEP,-3,-1,-1,4)
    bag.box(GOLD,-3,0,-1,1)
    head_y = h-29+(1 if i%8 in (3,4) else 0)
    if custom is None:
        head(im,ROOT+9,head_y,hat)
    else:
        im.alpha_composite(custom,(ROOT+9-custom.width//2,head_y+13-custom.height))
    a,b,c,d = scarf
    p.poly(INK,(-6,-21),(4,-18),(13,-18),(11,-12),(6,-11),(-6,-15))
    p.poly(b,(-5,-20),(5,-17),(11,-17),(10,-13),(6,-12),(-5,-16))
    p.line(c,(-4,-19),(7,-15),3)
    p.line(d,(5,-16),(10,-16))
    p.dot(a,(-5,-18),4)
    p.dot(c,(-5,-19),3)
    arm(im,(i+8)%N,h,True)
    return im


def cloth(i, breeze, scarf):
    im = Image.new('RGBA',SIZE)
    p = Pen(im)
    a,b,c,d = scarf
    for length,offset,phase in [(33,5,1.3),(47,0,0)]:
        ribbon = []
        for j in reversed(range(length)):
            u = j/(length-1)
            wave = sin(2*tau*i/N - 7*u + phase)
            y = round(HIP[i%8]-19+offset + u*(6-1.1*breeze)
                      + u*(1+breeze)*wave + 2*sin(4*u))
            x = ROOT-5-j
            width = (2 if offset else 3) - (1 if u>.86 else 0)
            ribbon.append((x,y,width,wave,j))
            p.line(INK,(x,y-width-1),(x,y+width+1),3)
        for x,y,width,wave,j in ribbon:
            p.line(a if offset else b,(x,y-width),(x,y+width))
            p.line(b if offset else c,(x,y-width),(x,y))
            if not offset and (wave < -.1 or j in (40,41)):
                p.line(d,(x,y-width),(x,y-width+(2*width if j in (40,41) else 0)))
    return im
