"""Compile v1 bilateral side-view locomotion drafts without changing the actor or library."""
from copy import deepcopy
import json
import math
from pathlib import Path
import re

from locomotion import Foot, RunCycle, bind_legs, periodic_lag, sole_depth
from motion_core import offset, turn

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT/"references/archetype.schema.json").read_text(encoding="utf8"))


def _check(value, rule, label):
    """Offline checks for the v1 schema subset. Semantic checks follow below."""
    if "$ref" in rule:
        rule = SCHEMA["$defs"][rule["$ref"].split("/")[-1]]
    types = dict(string=(str,),object=(dict,),array=(list,),number=(int,float),
                 integer=(int,),boolean=(bool,))
    kind = rule.get("type")
    if kind and type(value) not in types[kind]:
        raise ValueError(f"{label}: expected {kind}")
    if "const" in rule and (type(value)!=type(rule["const"]) or value!=rule["const"]):
        raise ValueError(label)
    if "enum" in rule and value not in rule["enum"]:
        raise ValueError(label)
    if kind in ("number","integer") and (
        not math.isfinite(value) or value<rule.get("minimum",-math.inf)
        or value>rule.get("maximum",math.inf) or value<=rule.get("exclusiveMinimum",-math.inf)
        or value>=rule.get("exclusiveMaximum",math.inf)):
        raise ValueError(label)
    if kind=="object":
        missing = set(rule.get("required",()))-value.keys()
        if missing:
            raise ValueError(f"{label}: missing {sorted(missing)}")
        for key,sub in rule.get("properties",{}).items():
            if key in value:
                _check(value[key],sub,label+"."+key)
    if kind=="array":
        if len(value)<rule.get("minItems",0):
            raise ValueError(label)
        for i,item in enumerate(value):
            _check(item,rule["items"],f"{label}[{i}]")
    if kind=="string" and (len(value)>rule.get("maxLength",math.inf)
                           or ("pattern" in rule and not re.fullmatch(rule["pattern"],value))):
        raise ValueError(label)


def validate(bp):
    _check(bp,SCHEMA,"blueprint")
    top,timing,keys = bp["topology"],bp["timing"],bp["key_poses"]
    if bp["category"]!="locomotion" or not timing["loop"]:
        raise ValueError("Only looping locomotion is supported")
    if top["symmetry"]!="bilateral_half" or timing.get("asymmetry_ratio",.5)!=.5:
        raise ValueError("This compiler expects alternating equal half-steps")
    times = [k["phase"] for k in keys]
    if times[0]!=0 or times!=sorted(set(times)) or times[-1]>=.5:
        raise ValueError("Half-step keys must increase from 0 to below 0.5")
    if not 1<=sum(k["signature"] for k in keys)<=2:
        raise ValueError("Expected one or two signature poses")
    if (top["hip_mode"]=="pendulum_walk")!=(top["duty_factor"]>=.5):
        raise ValueError("Walking and running contact schedules differ")
    for key in keys:
        for name,shift in (("lead_leg",0),("trail_leg",.5)):
            leg = key[name]
            stance = key["phase"]+shift<top["duty_factor"]
            if stance!=leg["grounded"] or stance!=(leg.get("anchor","none")!="none"):
                raise ValueError(f"Inconsistent contact at {key['tag']}")
            if stance and leg["foot_y"]!=0:
                raise ValueError("Support foot must be grounded")
        if any(a.get("hand_style","default")!="default" for a in key["arms"].values()):
            raise ValueError("Provide a compatible hand layer before changing style")
    return bp


def load_archetype(ref, *, project_root=None, skill_root=None):
    match = re.fullmatch(r"(?:(formal|draft):)?([a-z][a-z0-9_]{2,48})",ref)
    if not match:
        raise ValueError("Invalid blueprint reference")
    scope,name = match.groups()
    sources = {"formal":Path(skill_root or ROOT)/"archetypes/locomotion",
               "draft":Path(project_root or Path.cwd())/".pixel-motion/draft_archetypes"}
    matches = []
    for kind,folder in sources.items():
        path = folder/(name+".json")
        if (scope is None or scope==kind) and path.is_file():
            base = Path(skill_root or ROOT) if kind=="formal" else Path(project_root or Path.cwd())
            if not path.resolve().is_relative_to(base.resolve()) or path.resolve().parent!=folder.resolve():
                raise ValueError("Blueprint outside library")
            matches.append((kind,path))
    if len(matches)!=1:
        raise ValueError("Missing or ambiguous blueprint: "+ref)
    kind,path = matches[0]
    data = validate(json.loads(path.read_text(encoding="utf-8-sig")))
    if (data["id"],data["scope"])!=(name,kind):
        raise ValueError("ID or scope does not match file")
    return data


def extract_rig_metrics(rig_data, parts):
    p = rig_data["pivots"]
    legs = bind_legs(p,parts,rig_data["chains"],rig_data["stance"])
    def measure(chain):
        return sum(math.dist(p[a],p[b]) for a,b in zip(chain,chain[1:]))
    arms = rig_data["arms"]
    spine = rig_data["spine"]
    rest = sum(leg.pivot[1]+leg.toe[1]+1-p[leg.ids[0]][1] for leg in legs)/2
    return dict(legs=legs,leg_len=sum(l.upper+l.lower for l in legs)/2,
                arm_len=sum(map(measure,arms))/len(arms),torso_len=measure(spine),
                rest_height=rest+rig_data.get("neutral_hip_adjust",0),ground_y=rig_data["origin"][1],
                rest_hip_y=rig_data["origin"][1]-rest-rig_data.get("neutral_hip_adjust",0),binding=rig_data)


def blend(a,b,t):
    if isinstance(a,dict):
        return {k:blend(a[k],b[k],t) for k in a.keys() & b.keys()}
    if type(a) in (int,float) and type(b) in (int,float):
        return a+(b-a)*t
    return a


def ease(mode,t):
    return {"smooth":t*t*(3-2*t),"ease_in":t*t,"ease_out":t*(2-t),
            "snap":float(t>=.5),"hold":0.0,"linear":t}[mode]


def interpolate(keys,phase):
    # Physical sides never exchange layers. The landing leg changes at mid-cycle.
    t = phase%.5
    for a,b in zip(keys,keys[1:]+[dict(keys[0],phase=.5,lead_leg=keys[0]["trail_leg"],
                                       trail_leg=keys[0]["lead_leg"])]):
        if a["phase"]<=t<b["phase"]:
            u = (t-a["phase"])/(b["phase"]-a["phase"])
            return blend(a,b,ease(a.get("curve_to_next","smooth"),u))
    raise ValueError("Missing phase")


def compile_locomotion(blueprint, rig_metrics, *, overrides=None):
    return Plan(deepcopy(validate(blueprint)),rig_metrics,overrides or {})


class Plan(RunCycle):
    def __init__(self,bp,metrics,opts):
        if set(opts)-{"fps","speed_px_s","cycle_ms","height_scale","swing_scale"}:
            raise ValueError("Unknown actor override")
        self.bp,self.metrics = bp,metrics
        rig = metrics["binding"]
        self.legs,self.length = metrics["legs"],metrics["leg_len"]
        self.origin = rig["origin"]
        timing,top = bp["timing"],bp["topology"]
        self.fps = opts.get("fps",rig["fps"])
        ms = opts.get("cycle_ms",timing["default_cycle_ms"])
        self.step = round(self.fps*ms/2000)
        self.count = self.step*2
        if self.step<3:
            raise ValueError("Insufficient exposures for step")
        duty = top["duty_factor"]
        self.stance = round(duty*self.count)
        keys = bp["key_poses"]
        # Retain contact on discrete push-off keys, even if rounding duty alone drops it.
        self.stance = max(self.stance,1+max(round(p["phase"]*self.count)
                          for p in keys if p["lead_leg"]["grounded"]))
        if top["contact_mode"]=="tiptoe_tap":
            self.stance = max(1,math.floor(duty*self.count))
        if duty>.5:
            self.stance = max(self.stance,self.step+1)
        if not 1<=self.stance<self.count or (duty<.5 and self.stance>=self.step):
            raise ValueError("Cannot represent this duty at the requested fps")
        self.travel = opts.get("speed_px_s",bp["defaults"]["speed_leg_per_sec"]*self.length)/self.fps
        if self.stance>=self.count or not math.isfinite(self.travel) or self.travel<=0:
            raise ValueError("Invalid speed")
        # Snap authored push-off keys to the last supported exposure.
        keys = [dict(k,phase=min(k["phase"],(self.stance-1)/self.count))
                if k["lead_leg"]["grounded"] else k for k in keys]
        if any(a["phase"]>=b["phase"] for a,b in zip(keys,keys[1:])):
            raise ValueError("Increase fps to separate contact poses")
        self.signatures = [round(k["phase"]*self.count) for k in keys if k["signature"]]
        self.samples = [interpolate(keys,i/self.count) for i in range(self.count)]
        self.hips = [interpolate(keys,i/self.count+timing.get("hip_phase_lead",0))["hip"]
                     for i in range(self.count)]
        self.height_scale = opts.get("height_scale",1)
        self.channels = self.body(opts.get("swing_scale",1))

    def hip_height(self,i):
        return (self.metrics["rest_height"]+
                self.hips[i%self.count]["y_delta"]*self.length*self.height_scale)

    def surge(self,i):
        if not self.bp["topology"].get("allow_root_x_surge",True):
            return 0
        return self.hips[i%self.count]["x_surge"]*self.length

    def foot(self,i,side):
        j = (i+side*self.step)%self.count
        leg = self.legs[side]
        x,y = self.origin
        key = self.samples[j]["lead_leg" if j<self.step else "trail_leg"]
        pitch = key["foot_pitch_deg"]
        mode = self.bp["topology"]["contact_mode"]
        planted = j<self.stance
        lead = self.bp["key_poses"][0]["lead_leg"]["foot_x"]*self.length
        if planted:
            if mode=="tiptoe_tap":
                pitch = max(12,pitch)
            elif mode=="flat_heavy":
                pitch = min(10,max(0,pitch))
            elif mode=="midfoot_push":
                pitch = max(0,pitch)
            pivot = leg.toe
            if pitch<0:
                mask = leg.shoe.getchannel("A").point(lambda a:255 if a>=128 else 0)
                row = mask.getbbox()[3]-1
                heel = mask.crop((0,row,mask.width,row+1)).getbbox()[0]
                pivot = (heel-leg.pivot[0],leg.toe[1])
            shift = pivot[0]-turn(pivot,math.radians(pitch))[0]
            local = lead-j*self.travel+shift
            clearance = 0
        else:
            u = (j-self.stance+1)/(self.count-self.stance+1)
            timing = self.bp["timing"]
            wave = {"linear":u,"smooth_pullback":ease("smooth",u),
                    "snappy_whip":ease("smooth",u**.82),
                    "relaxed_sine":.5-.5*math.cos(math.pi*u),
                    "float_arc":ease("smooth",u**1.18)}[timing["swing_curve"]]
            locked = lead-j*self.travel+self.count*self.travel*wave
            weight = .9*math.sin(math.pi*u)
            local = locked*(1-weight)+self.length*key["foot_x"]*weight
            arch = math.sin(math.pi*u)**(1-timing["flight_hang"])
            lift = self.bp["defaults"]["clearance_ratio"]*arch
            clearance = max(1,round(self.length*(.65*key["foot_y"]+.35*lift)))
        xx = x+leg.hip_x+local
        return Foot((xx,y-sole_depth(leg,xx,pitch)-clearance),pitch,planted)

    def body(self, scale):
        rig = self.metrics["binding"]
        p = rig["pivots"]
        policy = self.bp["upper_policy"]
        mode = policy["arm_mode"]
        secondary = self.bp["secondary"]
        delays = [math.sin(math.tau*(2*i/self.count-.1)) for i in range(self.count)]
        follow = periodic_lag(delays,.07*secondary["phase_delay_scale"],self.fps)
        values = []
        for i,sample in enumerate(self.samples):
            t = math.tau*i/self.count
            hip = self.hips[i]
            s = math.cos(t+.62)
            lean = hip["torso_lean_deg"]
            v = dict(twist=s*policy["spine_twist_deg"]/12, stride=math.cos(t+.42),
                     trail=follow[i]*secondary["amp_scale"],bias=secondary["trail_bias_deg"])
            # Account for the lower spine already leaning in its binding.
            v["hips"] = lean*.54+4*s
            v["chest"] = lean*1.28+policy.get("shoulder_bob_ratio",0)*delays[i]*55
            v["scarf"] = v["chest"]-4
            v["head"] = hip["head_pitch_deg"]+.78*lean
            for side,(upper,lower,hand) in enumerate(rig["arms"]):
                arm = sample["arms"][("off_arm","weapon_arm")[side]]
                shoulder = arm["shoulder_forward_deg"]
                flex = arm["elbow_flex_deg"]
                if mode in ("active_pump","relaxed_swing"):
                    # Full-period arm opposition. The far hand keeps its own arc.
                    amp = 40 if mode=="active_pump" else 17
                    if not side:
                        shoulder = (-amp*math.cos(t+.56)*.75+.25*shoulder*(1 if i<self.step else -1))*scale
                        flex = .65*flex+(31 if mode=="active_pump" else 5)
                    elif mode=="active_pump":
                        shoulder = -68+7*s
                        flex = 15
                    else:
                        shoulder = -38+amp*.56*math.cos(t+.56)*scale
                        flex = 12
                elif mode=="trail_back":
                    shoulder = (-38 if side else -78)+.3*(shoulder+60)
                elif mode=="spread_glide":
                    shoulder = (-67 if side else 76)+.5*(shoulder-(-48 if side else 45))
                    flex = 10 if side else 16
                def forward(a,b):
                    dx,dy = offset(p[b],p[a])
                    return math.degrees(math.atan2(dx,dy))
                v[upper] = forward(upper,lower)-shoulder
                v[lower] = forward(lower,hand)-shoulder-flex
                v[hand] = (v[lower]*.6 if side else v[lower])+arm.get("wrist_offset_deg",0)
            values.append(v)
        return values
