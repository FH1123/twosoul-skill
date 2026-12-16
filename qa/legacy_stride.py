"""Side-view running stride. Geometry is in native pixels, +y down."""
from dataclasses import dataclass
from math import cos, radians, sin
from motion_core import knee


@dataclass(frozen=True)
class LegPose:
    hip: tuple
    knee: tuple
    ankle: tuple
    pitch: float
    planted: bool


# One stride at 20 Hz. A shared bob and an alternating swing, with four
# stance exposures per leg. Swing angles are relative to downward vertical.
_HEIGHT = (56, 52, 51, 55, 59, 60)
_FLIGHT = ((26,50,24),(36,62,45),(29,85,64),(9,100,75),
           (-21,99,69),(-51,80,51),(-69,40,25),(-61,4,-6))


def running_leg(index, side, origin, upper, lower, sole_drop, travel, scale):
    """Anchor the shoe throughout stance, then swing with fixed bone lengths."""
    if side not in (0,1) or min(upper,lower,sole_drop,travel,scale)<=0:
        raise ValueError("Expected a biped and positive dimensions")
    phase = (index+6*side)%12
    x,y = origin
    height = _HEIGHT[phase%6]*scale
    hip = (x+scale*(2 if side else -2),y-height)
    if phase<4:
        ankle = (hip[0]+(4/3-phase)*travel, y-sole_drop)
        return LegPose(hip,knee(hip,ankle,upper,lower),ankle,0,True)
    def pendulum(point, length, angle):
        return point[0]-length*sin(radians(angle)), point[1]+length*cos(radians(angle))
    thigh, calf, pitch = _FLIGHT[phase-4]
    joint = pendulum(hip,upper,thigh)
    return LegPose(hip,joint,pendulum(joint,lower,calf),pitch,False)
