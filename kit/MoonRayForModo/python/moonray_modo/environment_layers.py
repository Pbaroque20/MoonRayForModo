# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Bake environment layers in linear light to a cached latitude/longitude map."""
from .cache_folder import root as cache_root
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import uuid
from . import coordinates, native, textures


def blend(background, foreground, mode, opacity):
    def component(a,b):
        if mode=='normal': return b
        if mode=='multiply': return a*b
        if mode=='add': return a+b
        if mode=='subtract': return a-b
        if mode=='screen': return 1-(1-a)*(1-b)
        if mode=='divide': return a/max(1e-6,b)
        if mode=='difference': return abs(a-b)
        if mode=='darken': return min(a,b)
        if mode=='lighten': return max(a,b)
        if mode=='overlay': return 2*a*b if a<.5 else 1-2*(1-a)*(1-b)
        if mode=='hardlight': return 2*a*b if b<.5 else 1-2*(1-a)*(1-b)
        if mode=='exclusion': return a+b-2*a*b
        if mode=='softlight':
            d=((16*a-12)*a+4)*a if a<=.25 else math.sqrt(max(0,a))
            return a-(1-2*b)*a*(1-a) if b<=.5 else a+(2*b-1)*(d-a)
        if mode=='colordodge':return 1 if b>=1 else min(1,a/max(1e-6,1-b))
        if mode=='colorburn':return 0 if b<=0 else 1-min(1,(1-a)/max(1e-6,b))
        raise ValueError('Unsupported environment blend: '+mode)
    opacity = max(0,min(1,opacity))
    return [a+(component(a,b)-a)*opacity for a,b in zip(background,foreground)]


def alpha_index(xml):
    import xml.etree.ElementTree as ET
    start=xml.find('<ImageSpec');end=xml.find('</ImageSpec>',start)
    if start<0 or end<0:raise ValueError('Cannot read environment image metadata')
    spec=ET.fromstring(xml[start:end+len('</ImageSpec>')])
    value=spec.findtext('alpha_channel')
    if value is None:raise ValueError('Environment metadata omits alpha-channel information')
    return int(value)


def channel_count(xml):
    """How many channels an image has, from oiiotool's --info:format=xml."""
    import xml.etree.ElementTree as ET
    start=xml.find('<ImageSpec');end=xml.find('</ImageSpec>',start)
    if start<0 or end<0:raise ValueError('Cannot read environment image metadata')
    return int(ET.fromstring(xml[start:end+len('</ImageSpec>')]).findtext('nchannels') or 3)


_ALPHA = {}


def has_alpha(path):
    """Whether an image file has an alpha channel: never for Radiance HDR (or PFM); for others, as OIIO reads it (kept
    for each file as it stands). Unknown is taken as having one, which leaves the image to the layered path."""
    path = Path(path)
    if path.suffix.lower() in ('.hdr', '.hdri', '.pfm'):
        return False
    try:
        from . import textures
        facts = textures.tile_facts(path)
        if not facts:
            return True
        key = (str(textures.asset_path(path)), facts[0][1], facts[0][2])
        if key not in _ALPHA:
            # Kept in the Scene cache too: asking oiiotool took a car's first reading 17 s, at every start of Modo.
            from . import cache_folder
            held = cache_folder.kept('Alpha', ('alpha', 1) + key)
            if isinstance(held, bool):
                _ALPHA[key] = held
                return held
        if key not in _ALPHA:
            tool = native.tool('oiiotool.exe')
            result = subprocess.run([str(tool), '--info:format=xml', '-v', str(path)], env=native.environment(tool.parent),
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60,
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            _ALPHA[key] = alpha_index(result.stdout.decode(errors='replace')) >= 0
            if result.returncode == 0:
                cache_folder.keep('Alpha', ('alpha', 1) + key, _ALPHA[key])
        return _ALPHA[key]
    except (OSError, ValueError, subprocess.SubprocessError):
        return True


# An alpha from here on hides nothing (a hair under 1: numbers shrunk or written with fewer digits).
SOLID = .9999
# What whole() found of an image, by its path, time and size as the scene was read with them: its file laid out, or False.
_WHOLE = {}


def least(said):
    """The least value of a one-channel image, from what oiiotool's --printstats says: 1 for the largest a file of whole
    numbers holds."""
    import re
    found = re.search(r'Stats Min:\s*(\S+)\s*\((?:of\s+(\d+)|\w+)\)', said)
    if not found:
        raise ValueError('Cannot read the image\'s statistics')
    return float(found.group(1)) / float(found.group(2) or 1)


def solid(layer):
    """Whether an image layer's alpha leaves nothing of the image out: 1 or more in every pixel. The whole file is read
    for it (4 s for an 8K EXR), once: kept for the file as it stands. Not on Modo's thread."""
    from . import cache_folder
    key = ('solid', 1, str(layer['path']), layer.get('size'), layer.get('mtime'))
    held = cache_folder.kept('Alpha', key)
    if isinstance(held, bool):
        return held
    tool = native.tool('oiiotool.exe')
    def ask(*args):
        result = subprocess.run([str(tool)] + list(args), env=native.environment(tool.parent), stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=120, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        said = result.stdout.decode(errors='replace')
        if result.returncode:
            raise ValueError('Image conversion failed: ' + said[-600:])
        return said
    index = alpha_index(ask('--info:format=xml', '-v', str(layer['path'])))
    held = index < 0 or least(ask('--no-autopremult', str(layer['path']), '--ch', str(index), '--printstats')) >= SOLID
    cache_folder.keep('Alpha', key, held)
    return held


def whole(environment):
    """A layered environment as it is sent: where all it shows is an image whose alpha leaves nothing out, that image as a
    plain one's entry (environment_layout.laid_out), whole and at its own size as an HDRI without an alpha is, rather than
    baked at a smaller one with the layers it hides. Any other as it is. (A tester's 8K HDRI holds 200.1 in the alpha of
    each pixel: its maker's exposure was multiplied into all four channels.)"""
    from .environments import covers
    layers = environment.get('layers') or []
    if environment.get('kind') != 'stack' or not layers or layers[0].get('image_channel') != 'use':
        return environment
    top = dict(layers[0], image_channel='ignore')
    if (not covers(top) or '<UDIM>' in str(top['path']) or top.get('transformed') or top.get('corrections') or any(top.get('flips') or [])
            or any(layer.get('groups') or layer.get('effect') != 'envColor' for layer in layers)):
        return environment
    key = (top['path'], top.get('size'), top.get('mtime'))
    held = _WHOLE.get(key)
    if held is None or held and not textures.files_known() and not Path(held['path']).is_file():
        from .environment_layout import laid_out
        try:
            made = laid_out(top) if solid(top) else {}
        except (OSError, ValueError, subprocess.SubprocessError):
            made = {}
        held = _WHOLE[key] = {name: made[name] for name in ('path', 'mtime', 'size', 'laid_out_from')} if made.get('laid_out_from') else False
    return dict(top, **held) if held else environment


# Shrunk with oiiotool's sharp filter, a picture's very bright spots ring: an 8K HDRI's sun (16,000) left light of -756 about
# it in the map, which MoonRay sampled as black and white speckles, XPU2 darker and MoonLightIPR brighter (a Modo Dome
# Light's HDRI, the lights suite, 2026-12-15). No light is below none: clamped as it is shrunk.
CLAMPED = ['--clamp:min=0']


def image_pixels(layer, folder, width, height):
    """(colours, alpha) of a layer's image at this size, linear; alpha None where it hides nothing or is not used.

    The colours are the file's own numbers whatever its alpha, as Modo takes them (its renderer, 2026-12-29: EXR, TIFF,
    PNG and TGA alike): used, a pixel shows its colour times its alpha over what is under it. Until then they were
    divided by the alpha, for a format that is said to hold them multiplied by it: an EXR's of 0.5 came out twice as
    bright, and an HDRI with 200.1 in every pixel black. An alpha over 1 is taken as 1. (Modo does not hold it: it shows
    200.1 times such a picture less 199.1 times what is under it.)"""
    converter=native.tool('oiiotool.exe');runtime=converter.parent
    # Shrunk straight from the image, its colours taken to linear as prepare takes them (textures.color_conversion):
    # made into a full-size float texture first, a car's three 8k HDRs took 85 s of a first preview, only to be shrunk.
    # A set of UDIM tiles is made into one texture first, as before.
    colour=[];tiles='<UDIM>' in str(layer['path'])
    if tiles:
        source=textures.prepare(layer['path'],layer.get('srgb',False),mipmaps=False,color_space=layer.get('color_space',''),light=True)
        from . import conversions
        conversions.finished(source)  # read below, as the scene is written
    else:
        source=str(textures.asset_path(layer['path']))
        _,colour,_=textures.color_conversion(layer['path'],layer.get('srgb',False),layer.get('color_space',''))
    def run(args):
        result=subprocess.run([str(converter)]+args,env=native.environment(runtime),stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,timeout=120,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if result.returncode:raise ValueError('Environment conversion failed: '+result.stdout.decode(errors='replace')[-1000:])
        return result.stdout.decode(errors='replace')
    def read(args):
        target=folder/(uuid.uuid4().hex+'.pfm')
        try:
            # Floats, whatever the image holds: an 8-bit image, read straight, was written as an 8-bit PPM. Through a
            # TIFF (pfm_files): oiiotool's own PFM writer put the bands of a picture larger than one block of rows out
            # of order (an 8K HDRI); at the sizes laid here it is one block, but nothing here should hang on that.
            from .pfm_files import through_tiff
            through_tiff(lambda tiff:run(args+['-d','float','--compression','none','-o',str(tiff)]),target)
            with target.open('rb') as stream:
                if stream.readline().strip()!=b'PF':raise ValueError('Expected RGB PFM')
                w,h=map(int,stream.readline().split());scale=float(stream.readline());data=stream.read()
                if (w,h)!=(width,height) or len(data)!=w*h*12:raise ValueError('Invalid environment pixel dimensions')
                return struct.unpack(('<' if scale<0 else '>')+'%df'%(w*h*3),data)
        finally:
            if target.exists():target.unlink()
    channel=layer.get('image_channel','use')
    if channel not in ('use','ignore','only','red','green','blue'):raise ValueError('Unsupported environment image channel')
    info=run(['--info:format=xml','-v',source])
    # A grey image (one channel, or grey and alpha) read as that channel in red, green and blue. Asked for R, G and B
    # it had none of, it came out black ('R=0' is oiiotool's for a channel of zeros, not a copy of channel 0).
    grey=['--ch','0,0,0','--chnames','R,G,B'] if channel_count(info)<3 else []
    size=['--resize','%dx%d!'%(width,height)]
    # As the file holds them: OIIO multiplies a PNG's colours by its alpha as it reads it. (A set of tiles made into one
    # texture above has been through that: divided again, as before.)
    straight=[source] if tiles else ['--no-autopremult',source]
    alpha=None;index=alpha_index(info) if channel in ('use','only') else -1
    if index>=0:
        held=['--clamp:min=0:max=1'] if channel=='use' else CLAMPED
        alpha=read(straight+['--ch',','.join([str(index)]*3)]+held+size+held)[::3]
        if channel=='use' and min(alpha)>=SOLID:alpha=None
    if tiles:
        args=straight+grey+size+CLAMPED+['--unpremult','--ch','R,G,B']
    elif channel=='use' and alpha is not None:
        # Each pixel counts by its alpha as the image is shrunk, as in Modo: the colour of a clear one is not seen.
        with_alpha=['--ch',('0,0,0,%d' if grey else 'R,G,B,%d')%index,'--chnames','R,G,B,A']
        args=straight+with_alpha+colour+['--clamp:clampalpha=1','--premult']+size+CLAMPED+['--unpremult','--ch','R,G,B']
    else:
        args=straight+grey+colour+size+CLAMPED+['--ch','R,G,B']
    if channel=='only':
        if alpha is None:alpha=(1.0,)*(width*height)
        # Alpha is linear data; never apply an input color transform to it.
        controls=layer.get('corrections',{});flips=layer.get('flips',[False]*3)
        def corrected(a):
            value=max(0,a)**(1/controls.get('gamma',1))
            value=((value-.5)*controls.get('contrast',1)+.5)*controls.get('brightness',1)
            value=controls.get('low',0)+(controls.get('high',1)-controls.get('low',0))*value
            return [1-value if flip else value for flip in flips]
        pixels=tuple(v for a in alpha for v in corrected(a))
        return pixels,None
    controls=layer.get('corrections',{})
    if controls.get('gamma',1)!=1:args+=['--maxc','0','--powc',str(1/controls['gamma'])]
    if controls.get('contrast',1)!=1:args+=['--subc','.5','--mulc',str(controls['contrast']),'--addc','.5']
    if controls.get('brightness',1)!=1:args+=['--mulc',str(controls['brightness'])]
    if (controls.get('low',0),controls.get('high',1))!=(0,1):args+=['--mulc',str(controls.get('high',1)-controls.get('low',0)),'--addc',str(controls.get('low',0))]
    flips=layer.get('flips',[False]*3)
    if any(flips):args+=['--mulc',','.join('-1' if v else '1' for v in flips),'--addc',','.join('1' if v else '0' for v in flips)]
    if channel in ('red','green','blue'):args+=['--ch',','.join([{'red':'R','green':'G','blue':'B'}[channel]]*3)]
    return read(args),alpha


# Modo's sky gradients by the native blend's numbers (environments.gradient_color's kinds; any other is four colours).
GRADIENT_KINDS = {'constant': 0, 'overcast': 1, 'grad2': 2}


# A layered environment's map where the adapter lays it (native_layers): a physical sky alone at 2048 takes 0.15 s.
# Laid in Python it is the size asked (512 x 256 for MoonRay, MoonLightIPR's ENVIRONMENT_BAKE), or 256 x 128 with a
# physical sky.
NATIVE_SIZE, NATIVE_REALTIME_SIZE = (2048, 1024), (1024, 512)


# The environment_projections arithmetic the adapter must lay (MR_environment_projections_version): 2 from Modo's own
# Grid and Dots in an environment and its Light Probe turn (environment_projections.VERSION v2), 3 from Modo's own
# Triplanar procedurals (environment_projections.procedural_triplanar, v3).
PROJECTIONS_VERSION = 3


def projections_laid(library):
    """Whether the adapter lays environment_projections' present arithmetic (MR_environment_projected, of
    PROJECTIONS_VERSION): an adapter built before it laid procedurals and Light Probes otherwise."""
    if not hasattr(library, 'MR_environment_projected') or not hasattr(library, 'MR_environment_projections_version'):
        return False
    try:
        return int(library.MR_environment_projections_version()) >= PROJECTIONS_VERSION
    except Exception:
        return False


def with_projections(environment):
    """The environment with each procedural laid without a projection (the plain spherical one along Y) given that
    projection (environment_projections.plain), so that it is evaluated as Modo evaluates it, as any other projection's
    is; the environment itself where there is none."""
    layers = environment.get('layers') or []
    if not any(layer.get('kind') == 'procedural' and not layer.get('projection') for layer in layers):
        return environment
    from .environment_projections import plain
    made = []
    for layer in layers:
        if layer.get('kind') == 'procedural' and not layer.get('projection'):
            projection = plain(layer)
            if projection:
                layer = dict(layer, projection=projection)
        made.append(layer)
    return dict(environment, layers=made)


def native_layers(layers):
    """Whether the geometry adapter lays all of an environment's layers (native_blend): none in a group or a mask, none
    a texture gradient; a physical sky or a procedural only where it has MR_environment_layers. Asked before the
    layers' images are read, for the map's size: a physical sky laid in Python is held to 256 x 128 pixels."""
    from .layers import BLENDS
    from .rows import _native
    library = _native()
    if library is None or not hasattr(library, 'MR_environment_blend') or not layers:
        return False
    richer = hasattr(library, 'MR_environment_layers')
    if any(layer.get('projection') or layer.get('kind') == 'procedural' for layer in layers) and not projections_laid(library):
        # Laid by one of Modo's other projections (environment_projections), as every procedural now is (with_projections,
        # asked here before it is given one, for the map's size): an older adapter has none of them, or lays them by
        # older arithmetic.
        return False
    for layer in layers:
        if layer.get('groups') or layer.get('effect', 'envColor') != 'envColor' or layer.get('blend', 'normal') not in BLENDS:
            return False
        kind = layer['kind']
        if kind == 'gradient' or (kind in ('procedural', 'physical') and not richer):
            return False
        if kind == 'procedural':
            from .procedurals import NATIVE_KINDS
            if (layer.get('procedural') or {}).get('kind') not in NATIVE_KINDS:
                return False
    return True


def sky_numbers(layer):
    """A physical sky as MR_environment_layers takes it: the sun's direction, the table's clamp scale, normalize, the
    sky's gamma, whether the ground's colour moves the sky, the ground's colour, then the table daylight.sky blends for
    the sun's height and the haze (as daylight.color reads it)."""
    from .daylight import sky
    sun = [float(v) for v in layer['sun_direction'][:3]]
    length = math.sqrt(sum(v * v for v in sun))
    if length <= 0:
        raise ValueError('Invalid sun direction')
    values, scale = sky(math.degrees(math.asin(max(-1.0, min(1.0, sun[1] / length)))), float(layer.get('haze', 2.0)))
    albedo = layer.get('ground_albedo')
    moved = bool(albedo) and any(abs(v - .5) > 1e-6 for v in albedo)
    ground = [float(v) for v in (albedo or [.5] * 3)[:3]]
    return sun + [float(scale), 1.0 if layer.get('normalize') else 0.0, float(layer.get('sky_gamma', 1.0)), 1.0 if moved else 0.0] + ground + [float(v) for v in values]


def native_blend(layers, width, height):
    """The environment's layers laid over one another by the geometry adapter (MR_environment_layers, or
    MR_environment_blend in an older one), over all of the machine's threads: the map's floats, rows bottom up, as
    texture() writes them. None where it cannot (native_layers), for the loop in Python. A car's four layers took 15 s
    of a first preview there; a physical sky or a procedural were Python's until 2026-11-14."""
    import ctypes
    from array import array
    from .layers import BLENDS
    from .rows import _native
    library = _native()
    if not native_layers([layer for layer, *_ in layers]):
        return None
    richer = hasattr(library, 'MR_environment_layers')
    projected = any(layer.get('projection') for layer, *_ in layers)
    count = len(layers)
    kinds, modes, opacities, inverts = [], [], [], []
    images, alphas, turns, uvs, colours, gradients, held = [], [], [], [], [], [], []
    skies, patterns = [], []
    for layer, pixels, alpha, inv in layers:
        kind = layer['kind']
        if kind == 'image' and pixels is None:
            return None
        kinds.append(0 if kind == 'image' else 1 if kind == 'color' else 3 if kind == 'physical' else 4 if kind == 'procedural' else 2)
        if kind == 'physical':
            values = sky_numbers(layer)
            numbers = (ctypes.c_double * len(values))(*values)
            held.append(numbers)
            skies.append(ctypes.cast(numbers, ctypes.POINTER(ctypes.c_double)))
        else:
            skies.append(None)
        if kind == 'procedural':
            from .procedurals import native_settings
            settings = native_settings(layer['procedural'])
            numbers = (ctypes.c_double * len(settings))(*settings)
            held.append(numbers)
            patterns.append(ctypes.cast(numbers, ctypes.POINTER(ctypes.c_double)))
        else:
            patterns.append(None)
        modes.append(BLENDS[layer.get('blend', 'normal')])
        opacities.append(float(layer.get('opacity', 1)))
        inverts.append(1 if layer.get('invert') else 0)
        a, b, c, d, e, f = layer.get('uv_matrix', [1, 0, 0, 0, 1, 0])
        rotation = layer.get('rotation', 0)
        sx, sy = layer.get('scale', [1, 1])
        uvs += [a, b, c, d, e, f, math.cos(rotation), math.sin(rotation), sx, sy]
        turns += [inv[j * 4 + i] for j in range(3) for i in range(3)] if inv is not None else [0.0] * 9
        colours += [float(v) for v in (layer.get('color') or [0, 0, 0])[:3]] if kind == 'color' else [0.0] * 3
        if kinds[-1] == 2:
            gradients.append(GRADIENT_KINDS.get(kind, 3))
            for key in ('zenith', 'sky', 'ground', 'nadir'):
                gradients += [float(v) for v in (layer.get(key) or [0, 0, 0])[:3]]
            gradients += [float(layer.get('sky_exponent', 1)), float(layer.get('ground_exponent', 1))]
        else:
            gradients += [0.0] * 15
        if kind == 'image':
            image = array('f', pixels)
            if len(image) != width * height * 3:
                return None
            held.append(image)
            images.append(ctypes.cast(image.buffer_info()[0], ctypes.POINTER(ctypes.c_float)))
            if alpha is not None:
                coverage = array('f', alpha)
                held.append(coverage)
                alphas.append(ctypes.cast(coverage.buffer_info()[0], ctypes.POINTER(ctypes.c_float)))
            else:
                alphas.append(None)
        else:
            images.append(None)
            alphas.append(None)
    numbers = lambda kind, values: (kind * len(values))(*values)
    pointers = lambda values: (ctypes.POINTER(ctypes.c_float) * count)(*values)
    doubles = lambda values: (ctypes.POINTER(ctypes.c_double) * count)(*values)
    out = array('f', bytes(width * height * 12))
    common = (width, height, count, numbers(ctypes.c_int, kinds), numbers(ctypes.c_int, modes), numbers(ctypes.c_double, opacities),
              numbers(ctypes.c_int, inverts), pointers(images), pointers(alphas), numbers(ctypes.c_double, turns),
              numbers(ctypes.c_double, uvs), numbers(ctypes.c_double, colours), numbers(ctypes.c_double, gradients))
    if projected:
        # Each image and procedural laid by its own projection (environment_projections.numbers; 0 the plain one).
        from .environment_projections import numbers as projection_numbers
        laid = [v for layer, *_ in layers for v in projection_numbers(layer.get('projection'))]
        function = library.MR_environment_projected
        if function.argtypes is None:
            function.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int] + [ctypes.c_void_p] * 14 + [ctypes.c_int]
            function.restype = ctypes.c_int
        done = function(*common, doubles(skies), doubles(patterns), numbers(ctypes.c_double, laid), out.buffer_info()[0], 0)
    elif richer:
        function = library.MR_environment_layers
        if function.argtypes is None:
            function.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int] + [ctypes.c_void_p] * 13 + [ctypes.c_int]
            function.restype = ctypes.c_int
        done = function(*common, doubles(skies), doubles(patterns), out.buffer_info()[0], 0)
    else:
        function = library.MR_environment_blend
        if function.argtypes is None:
            function.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int] + [ctypes.c_void_p] * 11 + [ctypes.c_int]
            function.restype = ctypes.c_int
        done = function(*common, out.buffer_info()[0], 0)
    return None if done else out


IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
# The layers the whole of whose look turns with their locator, and those that look the same however it turns.
PLACED_KINDS = ('image', 'procedural')
UNPLACED_KINDS = ('color', 'constant')


def held_placement(environment):
    """A stack whose placed layers (images, procedurals) all share one placement, with nothing else in it but plain
    colours, baked unturned once, its placement given to the environment light instead: (the stack with its layers
    at rest, their placement), or None where the stack cannot be turned whole that way (a gradient or sky, which reads
    height, or layers placed apart). Turning such an HDRI then changes only the light's transform, which MoonRay takes
    as a small update, rather than baking the stack again (seconds for each value)."""
    layers = environment.get('layers') or []
    if any(layer.get('projection') for layer in layers):
        # Modo's other projections read the locator's size and turn their own ways (environment_projections): baked as
        # placed, not turned whole.
        return None
    placed = [layer for layer in layers if layer.get('kind') in PLACED_KINDS]
    if not placed or any(layer.get('kind') not in PLACED_KINDS + UNPLACED_KINDS for layer in layers):
        return None
    matrices = {json.dumps(layer.get('matrix', IDENTITY)) for layer in placed}
    if len(matrices) != 1:
        return None
    placement = placed[0].get('matrix', IDENTITY)
    if placement == IDENTITY:
        return None
    rested = dict(environment, layers=[dict(layer, matrix=IDENTITY) if layer.get('kind') in PLACED_KINDS else layer for layer in layers])
    # The bake reads a placed layer through the inverse of its placement; the light, to show the same, is turned by it.
    return rested, coordinates.inverse(placement)


def turns_whole(environment):
    """Whether turning a stack's placed layers all together is a turn of its light and nothing more (held_placement), also from rest."""
    layers = environment.get('layers') or []
    placed = [layer for layer in layers if layer.get('kind') in PLACED_KINDS]
    return bool(placed and all(layer.get('kind') in PLACED_KINDS + UNPLACED_KINDS and not layer.get('projection') for layer in layers)
                and len({json.dumps(layer.get('matrix', IDENTITY)) for layer in placed}) == 1)


def texture(environment, width=512, height=256, renderer=True):
    """The layered environment composed into one linear latitude-longitude image (a PFM in the Environments cache), and
    for renderer the texture MoonRay reads made from it (textures.prepare, a .tx); MoonLightIPR, which makes its own
    images, takes the PFM itself (renderer False)."""
    from .environments import gradient_color
    from .daylight import color as daylight_color
    from .compositing import Groups
    from .procedurals import sample
    from .gradients import sample as gradient_sample
    from .procedurals import environment_sample
    environment = with_projections(environment)
    if any(layer['kind']=='physical' for layer in environment['layers']) and not native_layers(environment['layers']):
        # Laid in Python, pixel by pixel, a physical sky is held to this size for time; the adapter lays it at the size asked.
        width,height = 256,128
    # A stack with a layer laid by one of Modo's other projections is named by their arithmetic's version too.
    from .environment_projections import VERSION
    projected = VERSION + '|' if any(layer.get('projection') for layer in environment['layers']) else ''
    # One with an image is named anew since 2026-12-29: those made before had its colours divided by its alpha (image_pixels).
    made = 'stack-v12-straight' if any(layer['kind']=='image' for layer in environment['layers']) else 'stack-v11-clamped'
    digest = hashlib.sha256(('%s|%s%dx%d|'%(made,projected,width,height)+json.dumps([environment,textures._policy.get()],sort_keys=True)).encode()).hexdigest()
    folder = cache_root() / 'Environments'
    folder.mkdir(parents=True,exist_ok=True)
    target = folder/(digest+'.pfm')
    if not target.exists():
        layers = []
        # The images read side by side, each by a converter of its own: one after another, a car's three HDRs took
        # three times as long.
        ordered = list(reversed(environment['layers']))
        images = [layer for layer in ordered if layer['kind']=='image']
        if len(images) > 1:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=min(4, len(images))) as pool:
                read = dict(zip(map(id, images), pool.map(lambda layer: image_pixels(layer,folder,width,height), images)))
        else:
            read = {id(layer): image_pixels(layer,folder,width,height) for layer in images}
        for layer in ordered:
            pixels,alpha = read[id(layer)] if layer['kind']=='image' else (None,None)
            inv = coordinates.inverse(layer['matrix']) if 'matrix' in layer else None
            layers.append((layer,pixels,alpha,inv))
        staged = folder/(digest+'-'+uuid.uuid4().hex+'.pfm')
        try:
            blended = native_blend(layers, width, height)
            with staged.open('wb') as out:
                out.write(('PF\n%d %d\n-1.0\n'%(width,height)).encode())
                if blended is not None:
                    out.write(blended.tobytes())
                for y in (range(height) if blended is None else ()):
                    latitude = ((y+.5)/height-.5)*math.pi
                    for x in range(width):
                        longitude = ((x+.5)/width-.5)*2*math.pi
                        direction = (math.sin(longitude)*math.cos(latitude), math.sin(latitude), math.cos(longitude)*math.cos(latitude))
                        pending_masks={}
                        def composite(a,b,group,mask,effect):
                            weight=group.get('opacity',1)
                            if mask is not None:weight*=sum(mask)/3
                            if group['id'] in pending_masks:weight*=sum(pending_masks[group['id']])/3
                            if group.get('invert') and effect=='envColor':b=[1-c for c in b]
                            return blend(a,b,group.get('blend','normal'),weight)
                        scopes=Groups({'envColor':[0,0,0],'groupMask':[1,1,1],**{key:[0,0,0] for key in textures.INTERNAL_EFFECTS}},None,composite)
                        for layer,pixels,alpha,inv in layers:
                            scopes.select(layer.get('groups',[]))
                            effect=layer.get('effect','envColor')
                            coverage=1.0
                            if layer['kind']=='gradient':
                                values=scopes.current[layer['gradient']['input']]
                                foreground=gradient_sample(layer['gradient'],sum(values)/3)
                                if 'alpha' in layer['gradient']:
                                    coverage=gradient_sample(dict(layer['gradient'],colors=[[v]*3 for v in layer['gradient']['alpha']]),sum(values)/3)[0]
                            elif layer['kind']=='color':
                                foreground=layer['color']
                            elif layer.get('projection') and layer['kind']=='procedural':
                                # Modo lays its projections by the world's direction, which the renderers show this
                                # picture's columns the other way round from (as a physical sky's, below).
                                world=(-direction[0],direction[1],direction[2])
                                from .environment_projections import procedural as projected_procedural
                                foreground,coverage=projected_procedural(layer['projection'],layer['procedural'],world,environment_sample)
                            elif layer.get('projection') and pixels is not None:
                                from .environment_projections import sample as projected_sample
                                world=(-direction[0],direction[1],direction[2])
                                foreground,coverage=projected_sample(layer['projection'],pixels,alpha,width,height,world)
                            elif layer['kind']=='procedural':
                                d=direction if inv is None else [sum(direction[j]*inv[j*4+i] for j in range(3)) for i in range(3)]
                                length=max(1e-12,math.sqrt(sum(v*v for v in d)))
                                uv=(.5+math.atan2(d[0],d[2])/(2*math.pi),.5+math.asin(max(-1,min(1,d[1]/length)))/math.pi)
                                u,v=coordinates.transform_uv(layer,[uv])[0]
                                foreground,coverage=sample(layer['procedural'],u,v)
                            elif pixels is None:
                                # The renderers show this picture's columns from right to left of the way they are worked out here,
                                # which only a sky with a sun in it can tell.
                                foreground = daylight_color((-direction[0],direction[1],direction[2]),layer) if layer['kind']=='physical' else gradient_color(layer,direction[1])
                            else:
                                d = direction if inv is None else [sum(direction[j]*inv[j*4+i] for j in range(3)) for i in range(3)]
                                length = max(1e-12, math.sqrt(sum(v*v for v in d)))
                                uv=(.5+math.atan2(d[0],d[2])/(2*math.pi),
                                    .5+math.asin(max(-1,min(1,d[1]/length)))/math.pi)
                                u,v=coordinates.transform_uv(layer,[uv])[0]
                                u,v=u*width-.5,v*height-.5
                                ix,iy = math.floor(u),math.floor(v)
                                tx,ty = u-ix,v-iy
                                foreground = [0,0,0];coverage=0.0 if alpha is not None else 1.0
                                for dx,dy,weight in ((0,0,(1-tx)*(1-ty)),(1,0,tx*(1-ty)),(0,1,(1-tx)*ty),(1,1,tx*ty)):
                                    index = (max(0,min(height-1,iy+dy))*width+(ix+dx)%width)*3
                                    a=max(0,min(1,alpha[index//3])) if alpha is not None else 1.0
                                    if alpha is not None:coverage+=a*weight
                                    foreground = [c+pixels[index+k]*weight*a for k,c in enumerate(foreground)]
                                if alpha is not None:foreground=[c/max(1e-12,coverage) for c in foreground]
                            if layer.get('invert'): foreground = [1-c for c in foreground]
                            row_mask=pending_masks.pop(layer.get('layer_identity'),None)
                            if row_mask is not None:coverage*=sum(row_mask)/3
                            if effect=='layerMask':
                                pending_masks[layer.get('mask_target','')]=blend([1,1,1],foreground,layer.get('blend','normal'),layer.get('opacity',1)*coverage)
                            else:
                                scopes.current[effect]=blend(scopes.current[effect],foreground,layer.get('blend','normal'),layer.get('opacity',1)*coverage)
                                scopes.used.add(effect)
                        color=scopes.finish()[0]['envColor']
                        out.write(struct.pack('<3f',*color))
            staged.replace(target)
        finally:
            if staged.exists(): staged.unlink()
    return textures.prepare(target,False,mipmaps=False,light=True) if renderer else str(target)
