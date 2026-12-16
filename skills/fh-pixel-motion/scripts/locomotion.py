"""Ground-relative side-view run cycles. Angles in degrees at the profile boundary.

All coordinates are native pixel centres. Ground denotes the first row below
the sole. One step is half a cycle. Footprints are in moving world space.
"""
from dataclasses import dataclass
import math

from motion_core import continuous_layer, knee, offset, rotation, turn


@dataclass(frozen=True)
class Run:
    step_ratio: float
    cadence_hz: float
    air_ratio: float
    heel_lift_deg: float
    clearance_ratio: float
    hip_bob_ratio: float
    landing_drop: float
    torso_lean_deg: float
    arm_swing_deg: float
    lag_seconds: float

    def __post_init__(self):
        if (not all(math.isfinite(v) for v in vars(self).values())
                or min(self.step_ratio, self.cadence_hz, self.clearance_ratio) <= 0
                or min(self.hip_bob_ratio, self.landing_drop, self.lag_seconds) < 0
                or not 0 < self.air_ratio < 1 or not 0 <= self.heel_lift_deg < 90):
            raise ValueError("Invalid run profile. Walking requires a double support model.")


@dataclass(frozen=True)
class Leg:
    ids: tuple
    upper: float
    lower: float
    hip_x: float
    toe: tuple
    shoe: object
    pivot: tuple


@dataclass(frozen=True)
class Foot:
    ankle: tuple
    pitch: float
    planted: bool


def bind_legs(pivots, art, chains, stance):
    """Two chains, independently named, both facing right. Infer sole from art."""
    if len(chains) != 2 or len(stance) != 2:
        raise ValueError("Expected two leg chains and two hip offsets")
    legs = []
    for ids, hip_x in zip(chains, stance):
        a, b, c = (pivots[n] for n in ids)
        shoe = art[ids[2]]
        alpha = shoe.getchannel("A").point(lambda x: 255 if x >= 128 else 0)
        box = alpha.getbbox()
        upper, lower = math.dist(a,b), math.dist(b,c)
        if not box or min(upper, lower) <= 0:
            raise ValueError("Missing solid shoe or degenerate leg")
        y = box[3]-1
        edge = alpha.crop((0,y,shoe.width,y+1)).getbbox()[2]-1
        legs.append(Leg(tuple(ids),upper,lower,hip_x,offset((edge,y),c),shoe,c))
    return legs


def render_layer(art, pivot, position, angle, size):
    c, s = math.cos(angle), math.sin(angle)
    x, y = position
    a, b = turn((x+.5,y+.5),-angle)
    return continuous_layer(art, size, (c,s,pivot[0]+.5-a,-s,c,pivot[1]+.5-b))


def smooth(t):
    return t*t*(3-2*t)


def curve(t, keys):
    for (t0,v0),(t1,v1) in zip(keys, keys[1:]):
        if t <= t1:
            return v0+(v1-v0)*smooth((t-t0)/(t1-t0))
    return keys[-1][1]


def sole_depth(leg, x, pitch):
    """Use exactly the render sampler, including the fractional horizontal phase.

    Measure on an isolated canvas to avoid clipping a rotated boot at the floor.
    """
    box = leg.shoe.getbbox()
    radius = math.ceil(max(math.dist(leg.pivot,(u,v))
                           for u in box[::2] for v in box[1::2]))+2
    probe = (radius+x-math.floor(x),radius)
    tile = render_layer(leg.shoe,leg.pivot,probe,math.radians(pitch),(radius*2,)*2)
    return tile.getchannel("A").point(lambda a: 255 if a>=128 else 0).getbbox()[3]-radius


class RunCycle:
    def __init__(self, legs, profile, fps, origin):
        self.legs, self.profile, self.fps, self.origin = legs, profile, fps, origin
        self.length = sum(l.upper+l.lower for l in legs)/2
        # Quantize once per step, never per joint. Report the baked timing.
        self.step = round(fps/profile.cadence_hz)
        self.stance = round(self.step*(1-profile.air_ratio))
        if not 3 <= self.stance < self.step:
            raise ValueError("Increase sample rate to represent stance and flight")
        self.count = 2*self.step
        self.travel = profile.step_ratio*self.length/self.step

    def foot(self, i, side):
        leg, p = self.legs[side], self.profile
        phase = (i+side*self.step)%self.count
        # Position the front contact slightly ahead of mid-stance.
        lead = (self.stance-1)*.45*self.travel
        planted = phase < self.stance
        clearance = 0
        if planted:
            t = phase/(self.stance-1)
            pitch = p.heel_lift_deg*curve(t,[(0,.23),(.3,0),(.67,0),(1,1)])
            advance = 0
        else:
            t = (phase-self.stance+1)/(self.count-self.stance+1)
            pitch = curve(t,[(0,p.heel_lift_deg),(.35,72),(.62,45),
                             (.91,-8),(1,.23*p.heel_lift_deg)])
            # Smooth world-space advance, delayed slightly during heel recovery.
            advance = self.count*self.travel*smooth(t-.58*t*(1-t)**2)
            clearance = max(1,round(self.length*p.clearance_ratio*curve(
                t,[(0,0),(.32,1),(.57,.46),(.78,.6),(1,0)])))
        x0, ground = self.origin
        # Rotate about the front support during stance. Release the horizontal
        # pivot in flight, easing back into the next toe contact.
        roll = leg.toe[0]-turn(leg.toe,math.radians(pitch))[0]
        if not planted:
            roll *= max(0,1-4*min(t,1-t))
        x = x0+leg.hip_x+lead-self.travel*phase+advance+roll
        y = ground-sole_depth(leg,x,pitch)-clearance
        return Foot((x,y),pitch,planted)

    def hip_height(self,i):
        t = i%self.step/self.step
        p = self.profile
        wave = .5-.5*math.cos(math.tau*(t-.3))
        compression = max(0,math.cos(math.tau*(t-.23)))**2
        sole = sum(leg.toe[1]+1 for leg in self.legs)/2
        return sole+(.82+p.hip_bob_ratio*wave-p.landing_drop*compression)*self.length

    def surge(self, i):
        return 0

    def solve(self, i, feet=None, height=None):
        """One common pelvis. Clamp it to both reach intervals before solving."""
        if feet is None:
            feet = [self.foot(i,s) for s in range(2)]
        x,y = self.origin
        x += self.surge(i)
        low, high = 0, math.inf
        for leg, foot in zip(self.legs, feet):
            dx = foot.ankle[0]-(x+leg.hip_x)
            maximum = (leg.upper+leg.lower)*.998
            if abs(dx)>=maximum:
                raise ValueError(f"Frame {i}: reduce step ratio")
            minimum = abs(leg.upper-leg.lower)+.001*self.length
            rise = y-foot.ankle[1]
            low = max(low,rise+math.sqrt(max(0,minimum**2-dx**2)))
            high = min(high,rise+math.sqrt(maximum**2-dx**2))
        if low>high:
            raise ValueError(f"Frame {i}: incompatible foot targets")
        requested = self.hip_height(i) if height is None else height
        h = min(high,max(low,requested))
        joints = []
        for leg,foot in zip(self.legs,feet):
            hip = (x+leg.hip_x,y-h)
            joints.append((hip,knee(hip,foot.ankle,leg.upper,leg.lower),foot.ankle))
        return joints,feet,h-requested

    def transforms(self, pivots, joints, feet):
        result = {}
        for leg,(a,b,c),foot in zip(self.legs,joints,feet):
            upper,lower,shoe = leg.ids
            for name,end,v,w in ((upper,lower,a,b),(lower,shoe,b,c)):
                vector = offset(pivots[end],pivots[name])
                result[name] = v,rotation(vector,offset(w,v))
            result[shoe] = c,math.radians(foot.pitch)
        return result


def support_check(leg, foot, shoe_layer, ground, distance, reference=None):
    """Audit both geometric support and rendered solids, never infer from IK alone."""
    solid = shoe_layer.getchannel("A").point(lambda a: 255 if a>=128 else 0)
    box = solid.getbbox()
    if box is None or box[3]>ground:
        raise ValueError("Shoe missing or penetrating ground")
    if not foot.planted:
        if box[3]>=ground:
            raise ValueError("Swing touches floor")
        return {"clearance":ground-box[3]}
    if box[3]!=ground:
        raise ValueError("Missing contact")
    row = solid.crop((0,ground-1,solid.width,ground))
    contact = [x+distance for x,a in enumerate(row.tobytes()) if a]
    toe = foot.ankle[0]+turn(leg.toe,math.radians(foot.pitch))[0]+distance
    if min(abs(toe-x) for x in contact)>1.5:
        raise ValueError("Sole artwork misses the intended support")
    if reference is not None:
        if (abs(reference["pivot"]-toe)>1 or
                abs(reference["front"]-max(contact))>1.5 or
                min(abs(a-b) for a in contact for b in reference["contact"])>1):
            raise ValueError("Foot slipped during stance")
    return dict(pivot=toe,front=max(contact),contact=contact,clearance=0)


def periodic_lag(values, seconds, fps):
    """Steady periodic solution for a first-order follower, including frame zero."""
    if not seconds:
        return list(values)
    decay = math.exp(-1/(fps*seconds))
    value = sum(v*decay**k for k,v in enumerate(reversed(values)))
    value *= (1-decay)/(1-decay**len(values))
    result = []
    for target in values:
        value += (1-decay)*(target-value)
        result.append(value)
    return result


def body_channels(cycle):
    """Normalized cyclic drives. The rig maps these to its own neutral poses."""
    p = cycle.profile
    phases = [math.tau*i/cycle.count for i in range(cycle.count)]
    pulse = [math.sin(2*t-.6) for t in phases]
    trail = periodic_lag(pulse,p.lag_seconds,cycle.fps)
    return [dict(lean=p.torso_lean_deg, swing=p.arm_swing_deg*math.cos(t+.62),
                 forearm=p.arm_swing_deg*math.cos(t+.45),
                 wrist=p.arm_swing_deg*math.cos(t+.32),
                 twist=math.cos(t+.62), compression=pulse[i], trail=trail[i],
                 stride=math.cos(t+.42), head=math.sin(2*t-1))
            for i,t in enumerate(phases)]


def pose_body(pivots, links, pelvis, channels, transforms):
    """Topologically ordered attachments. Offsets and angle gains belong to rig data."""
    for link in links:
        name = link["id"]
        if name in transforms:
            raise ValueError("Duplicate binding: "+name)
        if "parent" not in link:
            position = pelvis
        else:
            parent = link["parent"]
            anchor, angle = transforms[parent]
            delta = link.get("offset",offset(pivots[name],pivots[parent]))
            u,v = turn(delta,angle)
            position = (anchor[0]+u,anchor[1]+v)
        degrees = link.get("rest",0)+sum(
            channels[key]*gain for key,gain in link.get("gains",{}).items())
        transforms[name] = (position,math.radians(degrees))
    return transforms


class BipedRun:
    """Native renderer for a bound rig. Optional overrides isolate experimental tracks."""
    def __init__(self, pivots, art, binding, profile, fps, origin, size, constants=None, *, plan=None):
        self.pivots, self.art, self.binding = pivots, art, binding
        self.size = size
        self.constants = constants or {}
        self.legs = bind_legs(pivots,art,binding["chains"],binding["stance"])
        self.cycle = plan if plan is not None else RunCycle(self.legs,profile,fps,origin)
        self.channels = plan.channels if plan is not None else body_channels(self.cycle)
        self.shoes = {leg.ids[2] for leg in self.legs}
        order = binding["order"]
        if len(set(order))!=len(order) or set(order)!=set(art):
            raise ValueError("Expected every part exactly once")

    def frame(self, i, feet=None, height=None, reference_body=None):
        from PIL import Image
        cycle = self.cycle
        joints, feet, adjustment = cycle.solve(i,feet,height)
        transforms = cycle.transforms(self.pivots,joints,feet)
        if reference_body is not None:
            transforms.update({k:v for k,v in reference_body.items() if k not in transforms})
        else:
            dx,dy = self.binding["pelvis_offset"]
            pelvis = cycle.origin[0]+dx+cycle.surge(i),joints[0][0][1]+dy
            channels = dict(self.channels[i%cycle.count],**self.constants)
            pose_body(self.pivots,self.binding["links"],pelvis,channels,transforms)
        if set(transforms)!=set(self.art):
            raise ValueError("Pose and sprite layer sets differ")
        frame = Image.new("RGBA",self.size)
        layers = {}
        ground = cycle.origin[1]
        for name in self.binding["order"]:
            layer = render_layer(self.art[name],self.pivots[name],*transforms[name],self.size)
            if name in self.shoes and ground<self.size[1]:
                below = (0,ground,self.size[0],self.size[1])
                # Never hide a penetrating sole. Drop only the sampler's subthreshold fringe.
                if layer.getchannel("A").crop(below).getextrema()[1]>=128:
                    raise ValueError(f"Solid shoe below floor at frame {i}")
                layer.paste((0,0,0,0),below)
            layers[name] = layer
            frame.alpha_composite(layer)
        return frame,layers,transforms,feet,adjustment


def generate(rig, plan):
    """Return a reusable frame sampler. Pose review need only sample key frames."""
    return BipedRun(rig["pivots"],rig["art"],rig,None,plan.fps,rig["origin"],
                    tuple(rig["size"]),{"selection":rig.get("selection",0)},plan=plan)


def from_blueprint(rig, blueprint_ref, overrides=None, *, project_root=None):
    from archetypes import compile_locomotion, extract_rig_metrics, load_archetype
    bp = load_archetype(blueprint_ref,project_root=project_root)
    metrics = extract_rig_metrics(rig,rig["art"])
    return generate(rig,compile_locomotion(bp,metrics,overrides=overrides))
