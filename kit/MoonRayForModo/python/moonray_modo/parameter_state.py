# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Value-state comparison for graph properties, independent of Qt."""
import math
from . import editor_style
from .node_defaults import value as declared_default

# A value's text by its state (state): as it starts, edited, and greyed out where a connection gives the value.
DEFAULT_COLOR,EDITED_COLOR,CONNECTED_COLOR=editor_style.TEXT,editor_style.EDITED,editor_style.CONNECTED

# The values that go round a circle, and the range a slider gives each where the node declares none: hues in degrees, angles
# in degrees. A range the node declares comes first (some hues run from 0 to 1). A number can still be typed past the ends.
RADIAL={'hue':(0.0,360.0),'hue_shift':(0.0,360.0),'glitter_color_hue_variation':(0.0,1.0),'angle':(-180.0,180.0),'rotation':(-180.0,180.0),
        'rotation_angle':(-180.0,180.0),'flow_angle':(-180.0,180.0),'crease_threshold':(0.0,180.0),'warp_thread_elevation':(-90.0,90.0),
        'primary_specular_offset':(-10.0,10.0),'secondary_specular_offset':(-10.0,10.0),'transmission_offset':(-10.0,10.0)}

def slider_range(key,spec):
    """The (low, high) of a slider for a property that goes round a circle, or None for any other."""
    if key not in RADIAL or spec.get('type') not in ('Float','Double') or spec.get('enum'):return None
    low,high=RADIAL[key]
    return (float(str(spec.get('min',low)).rstrip('f')),float(str(spec.get('max',high)).rstrip('f')))

def default(spec,kind=None,key=None):
    return declared_default(spec)

def equal(a,b):
    if isinstance(a,bool) or isinstance(b,bool):return type(a) is type(b) and a==b
    if isinstance(a,(int,float)) and isinstance(b,(int,float)):
        # Controls expose six decimals. Avoid marking their rounding as an edit.
        return math.isfinite(a) and math.isfinite(b) and math.isclose(a,b,rel_tol=0.0,abs_tol=5e-7)
    if isinstance(a,(list,tuple)) and isinstance(b,(list,tuple)):
        return len(a)==len(b) and all(equal(x,y) for x,y in zip(a,b))
    if isinstance(a,dict) and isinstance(b,dict):
        return a.keys()==b.keys() and all(equal(a[k],b[k]) for k in a)
    return type(a) is type(b) and a==b

def state(value,spec,kind=None,key=None,connected=False):
    """'connected' for an input with a connection (its number is kept but not used: the connection gives the value), 'edited'
    for a value that is not the one it starts as, '' for one that is."""
    if connected:return 'connected'
    return 'edited' if not equal(value,default(spec,kind,key)) else ''


def color(value,spec,kind=None,key=None,connected=False):
    return {'connected':CONNECTED_COLOR,'edited':EDITED_COLOR,'':DEFAULT_COLOR}[state(value,spec,kind,key,connected)]


def shown_colour(value):
    """A colour part as Modo's forms show it, its swatches and numbers in sRGB; a material keeps it linear."""
    value = float(value)
    if value <= 0.0:
        return value
    return 12.92 * value if value <= 0.0031308 else 1.055 * value ** (1.0 / 2.4) - 0.055


BRIGHTER_PER_PIXEL = .005   # a Shift-drag on a colour's swatch: from black to white in 200 pixels


def brightened(start, pixels):
    """A colour as a Shift-drag on its swatch leaves it, as Modo's Shift-drag on a colour does: its parts, as shown, all
    up (right or up) or down by the same amount, each kept between 0 and 1 (one that was over 1 to begin with, as a
    compositor's tint can be, goes no higher than it was). Worked out from the colour as it was when the drag began, never
    from where the drag has got to: dragged up to white and back, it is its own colour again, not a grey."""
    change = float(pixels) * BRIGHTER_PER_PIXEL
    return [min(max(1.0, float(part)), max(0.0, float(part) + change)) for part in start]


def kept_colour(value):
    """A colour part as shown back to the linear value a material keeps."""
    value = float(value)
    if value <= 0.0:
        return value
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
