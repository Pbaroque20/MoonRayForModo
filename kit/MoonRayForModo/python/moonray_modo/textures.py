# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Cached, tiled/mipmapped texture preparation for MoonRay's ImageMap."""
from .cache_folder import root as cache_root
import hashlib
import re
import shutil
import os
from pathlib import Path
import subprocess
import tempfile
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
_policy=ContextVar("moonray_texture_policy",default={})
_collector=ContextVar("moonray_asset_collector",default=None)
# The textures a scene names that are not on this machine, while a scene is written (noting_missing).
_missing=ContextVar("moonray_missing_textures",default=None)
# What prepare is asked for, and what it gives (asked).
_asked=ContextVar("moonray_textures_asked",default=None)

def policy():
    """How the scene being written takes its images' colours (configuration)."""
    return _policy.get()

@contextmanager
def asked():
    """The textures asked for inside (prepare), each with what was given: [(what was asked, the texture)]."""
    found=[]
    token=_asked.set(found)
    try:yield found
    finally:_asked.reset(token)

def lost():
    """How many textures the scene being written names that are not there (noting_missing), so far."""
    return len(_missing.get() or ())

@contextmanager
def configuration(settings):
    from .assets import values
    token=_policy.set(values(settings))
    try:yield
    finally:_policy.reset(token)

@contextmanager
def collect_files(files):
    token=_collector.set(files)
    try:yield
    finally:_collector.reset(token)

@contextmanager
def noting_missing(found):
    """While a scene is written, the textures it names that cannot be found are listed in found."""
    token=_missing.set(found)
    try:yield
    finally:_missing.reset(token)

def missing(source):
    """Whether a texture (or every tile of a <UDIM> set) is not on this machine: the scene is then written with an
    empty texture path in its place, rather than not at all."""
    try:return not source_tiles(source)
    except OSError:return True

def note_missing(source):
    found=_missing.get()
    if found is not None and str(source) not in found:found.append(str(source))

def register(path):
    files=_collector.get()
    if files is not None:files.append(str(path))
    return str(path)

# Where a full path leads (asset_path), for RESOLVED_FRESH seconds: Windows is asked about each folder of it, and a car's
# textures were asked at every edit of a material, some 40 ms of Modo's thread.
_ABSOLUTE={}

# Whether a scene is being read just now, 'whole' or for an 'edit' (known_files), and what was found of its files: the files of
# an image, or the tiles of a set, by its path, and each one's size and time.
_KNOWN=ContextVar('moonray_files_known',default=None)
_TILES={}
_FACTS={}


@contextmanager
def known_files(edit=True):
    """A reading of the scene on Modo's thread, which waits for the disk as little as can be: with the disk busy a look takes 0.1
    to 0.3 s, and an edit of a material on a car made some fifty (disk_work). A scene read whole asks for each image file once
    (it asked up to five times). An edit's reading, of a scene read before, takes the files as they were found: a thread compares
    them with the disk (panel._assets_signed) and has the scene read whole where one is another by now. An image not found
    before, or named anew, is asked for by an edit as ever."""
    import time
    if not edit:
        # What is held from here on is what this reading finds.
        _TILES.clear();_FACTS.clear();now=time.monotonic()
        for held in (_RESOLVED,_ABSOLUTE):
            for key in [key for key,(at,_) in list(held.items()) if now-at>=RESOLVED_FRESH]:held.pop(key,None)
    token=_KNOWN.set('edit' if edit else 'whole')
    try:yield
    finally:_KNOWN.reset(token)


def files_known():
    """Whether the files made of a scene's images are taken as the last reading had them: in an edit's (known_files)."""
    return _KNOWN.get()=='edit'


def facts():
    """How the image files stand by the last reading, whole, and the edits since: {path: tile_facts}."""
    return {str(path):held for path,held in list(_FACTS.items())}


def asset_path(source):
    import time
    source=Path(source)
    held=_ABSOLUTE.get(source)
    if held is not None and (_KNOWN.get() or time.monotonic()-held[0]<RESOLVED_FRESH):return held[1]
    # Windows Python 3.9 rejects the UDIM token as an actual file name.
    # Resolve its directory (including short-path aliases), retaining the pattern.
    try:found=source.parent.resolve()/source.name if '<UDIM>' in source.name else source.resolve()
    except OSError:
        # A drive that is there but not ready (an empty card reader: "The device is not ready"): the image is missing, as on
        # a drive that is not there. The error ended the whole scene's reading (a scene made on another computer, 2026-12-24).
        return Path(os.path.abspath(source))
    # (A path from the current folder leads elsewhere once that changes.)
    if source.is_absolute():
        if len(_ABSOLUTE)>=4096:_ABSOLUTE.clear()
        _ABSOLUTE[source]=(time.monotonic(),found)
    return found


def color_rule(source):
    key=str(asset_path(source)).casefold()
    return next((r["space"] for r in _policy.get().get("rules",[]) if str(asset_path(r["path"])).casefold()==key),"")

def prepare(source,srgb=False,mipmaps=True,color_space="",light=False,native8=False):
    """The texture MoonRay reads made from an image. native8: the caller writes the Image Map's gamma from the result
    (native_gamma), so an 8-bit image may be kept 8-bit (eight_bit_textures); COLOURS: only where it is an sRGB one."""
    found=register(_ready(source,srgb,mipmaps,color_space,light,native8) or _prepare(source,srgb,mipmaps,color_space,light,native8))
    noted=_asked.get()
    if noted is not None:noted.append(((source,srgb,mipmaps,color_space,light,native8),found))
    return found


# The textures found made at the last look, by the image and what was asked of it: (the image file's size and time, the
# texture's file). A scene is written again at every edit of a material, and each of its images had its folder, its file
# and the cache gone through anew, some 3 ms an image; an image's own file is what may have changed.
_READY = {}


def _made(texture):
    try:
        return os.stat(texture).st_size > 0
    except OSError:
        return False


def _ready(source, srgb, mipmaps, color_space, light, native8):
    """The texture an image was made into before, where the image is the same file still and the texture is there; None
    where it is to be looked for (_prepare), as a UDIM set always is."""
    if '<UDIM>' in str(source):
        return None
    try:
        space, _, transform = color_conversion(source, srgb, color_space)
        asked = (str(source), transform, mipmaps, light, native8 if native8 and native.eight_bit_textures() else False, str(cache_root()))
        image = os.stat(str(source))
        stamp = image.st_size, image.st_mtime_ns
        held = _READY.get(asked)
        if held is not None and held[0] == stamp and _made(held[1]):
            return held[1]
        found = _prepare(source, srgb, mipmaps, color_space, light, native8)
    except (OSError, AttributeError):
        return None
    if len(_READY) >= 4096:
        _READY.clear()
    _READY[asked] = stamp, found
    return found


# MoonRay's own way with 8-bit images (the Source Override native.eight_bit_textures, on by default; the user,
# 2026-11-28): an 8-bit sRGB image kept 8-bit (maketx -d uint8, no colour conversion), and MoonRay's Image Map told to
# linearize it as it reads it (gamma on: a power of 2.2 on its RGB, ImageMap.json), as XPU2 does too
# (map_admission.h, eightBit). A quarter of the memory and of the reading of the 32-bit float the kit made of every image
# (a tester's Enterprise: 520 4K tiles, MoonRay's texture cache thrashing, 98% of its time in texturing). Such a
# texture's name says so ('.srgb8'), and native_gamma reads it. MoonLightIPR makes its own images from the sources.
SRGB8 = '.srgb8'
# An 8-bit image of values (roughness, metalness, a normal map: raw or linear, nothing to change in them) is kept 8-bit too,
# its gamma off ('.data8'; the user, 2026-12-29). As 32-bit float it took 5 s of a 4K normal map's 6.6 to pack, for
# 168 MB in place of 57: 67 of Sponza's 92 images, none with more than 8 bits. The full size is the image's own values
# either way; a smaller level is rounded by at most half of one of the image's own steps (1/510). A 16-bit or float
# image is made 32-bit float as before, and so is one a surface's height is read from (HEIGHTS, a graph's bump and
# displacement: their callers ask for COLOURS): from one texel to the next that rounding is a slope.
DATA8 = '.data8'
COLOURS = 'colours'
HEIGHTS = ('bump', 'coatBump', 'displace')
_EIGHT_BIT = {}


def native_gamma(prepared):
    """The Image Map gamma for a texture prepare made: '1' (on) for one kept 8-bit sRGB, '0' otherwise."""
    return '1' if SRGB8 in str(prepared) else '0'


def _png_depth(source):
    """The bits a sample of a PNG has, from its header; None where it is no PNG."""
    with open(str(source), 'rb') as file:
        head = file.read(26)
    return head[24] if len(head) == 26 and head[:8] == b'\x89PNG\r\n\x1a\n' and head[12:16] == b'IHDR' else None


def eight_bit(source):
    """Whether an image file holds 8 bits a channel (JPEG always, a PNG as its header says; other formats as oiiotool reads
    them); False where it cannot be told."""
    source = Path(source)
    suffix = source.suffix.lower()
    if suffix in ('.jpg', '.jpeg'):
        return True
    if suffix in ('.exr', '.hdr', '.pfm', '.tx', '.dds'):
        return False
    try:
        stat = source.stat()
    except OSError:
        return False
    key = (str(source), stat.st_size, stat.st_mtime_ns)
    if key in _EIGHT_BIT:
        return _EIGHT_BIT[key]
    if suffix == '.png':
        # oiiotool started for each took 4 s of every first preview of a scene with 135 of them.
        try:
            depth = _png_depth(source)
        except OSError:
            depth = None
        if depth:
            _EIGHT_BIT[key] = depth <= 8
            return _EIGHT_BIT[key]
    found = False
    try:
        tool = native.tool('oiiotool.exe')
        result = subprocess.run([str(tool), '--info', str(source)], env=native.environment(tool.parent), stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, timeout=60, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        words = result.stdout.replace(',', ' ').split()
        found = result.returncode == 0 and 'uint8' in words
    except (OSError, ValueError, subprocess.SubprocessError):
        found = False
    _EIGHT_BIT[key] = found
    return found


def _kept_eight_bit(source, space, native8, light, mipmaps):
    """How an image is kept 8-bit: SRGB8 or DATA8, its texture's name; '' where it is made 32-bit float."""
    if not (native8 and space in (('sRGB',) if native8 == COLOURS else ('sRGB', 'raw', 'linear')) and not light and mipmaps):
        return ''
    try:
        if not native.eight_bit_textures():
            return ''
    except AttributeError:
        return ''
    return (SRGB8 if space == 'sRGB' else DATA8) if eight_bit(source) else ''

from . import native

INTERNAL_EFFECTS = {'driverA','driverB','driverC','driverD'}

EFFECTS = {**{key:key for key in INTERNAL_EFFECTS}, 'diffCol': 'diffuseColor', 'specCol': 'specularColor',
           'rough': 'roughness', 'metallic': 'metallic', 'lumiCol': 'emissiveColor',
           'coatAmt': 'clearcoat', 'coatRough': 'clearcoatRoughness',
           'tranAmt': 'transmission', 'tranCol': 'transmissionColor', 'tranRough': 'refractionRoughness',
           'normal':'normal', 'normalCoat':'coatNormal', 'coatBump':'coatBump', 'diffRough':'diffuseRoughness', 'bump':'bump', 'diffAmt':'diffuseAmount',
           'specAmt':'specularAmount', 'layerMask':'singleLayerMask', 'groupMask':'layerMask', 'aniso':'anisotropy', 'lumiAmt':'emissiveAmount', 'dissolve':'presence',
           'subsCol':'subsurfaceColor', 'subsAmt':'subsurfaceAmount', 'ior':'ior',
           # Not material attributes: displacement goes to the material's NormalDisplacement, and a stencil
           # into its presence (graph.bindings).
           'displace':'_displacement', 'stencil':'_stencil'}
COLOR_EFFECTS = {'diffCol', 'specCol', 'lumiCol', 'tranCol', 'subsCol'}

# Shader Tree effect identifiers differ from advancedMaterial channel names.
# Retain the short names in the snapshot format for existing exported scenes.
EFFECT_ALIASES = {'diffColor': 'diffCol', 'specColor': 'specCol',
                  'lumiColor': 'lumiCol', 'tranColor': 'tranCol',
                  'tranAmount': 'tranAmt', 'coatAmount': 'coatAmt',
                  'diffAmount': 'diffAmt', 'specAmount': 'specAmt', 'lumiAmount': 'lumiAmt',
                  'subsColor':'subsCol', 'subsAmount':'subsAmt', 'anisotropic':'aniso'}


def source_tiles(source):
    """The files of an image by its path: {0: the file}, or a set's {tile number: file}; {} where there is none."""
    source, reading = asset_path(source), _KNOWN.get()
    held = _TILES.get(source) if reading else None
    if held is None or not held and reading == 'edit':
        held = _source_tiles(source)
        if len(_TILES) >= 4096: _TILES.clear()
        _TILES[source] = held
    return dict(held)


def tile_facts(source):
    """[(tile number, size, time changed)] of an image's files (source_tiles)."""
    source = asset_path(source)
    held = _FACTS.get(source) if _KNOWN.get() else None
    if held is None:
        found = [(number, path.stat()) for number, path in sorted(source_tiles(source).items())]
        held = [(number, stat.st_size, stat.st_mtime_ns) for number, stat in found]
        if len(_FACTS) >= 4096: _FACTS.clear()
        if held: _FACTS[source] = held
        else: _FACTS.pop(source, None)
    return list(held)


def _source_tiles(source):
    if '<UDIM>' not in source.name:
        return {0: source} if source.is_file() else {}
    if not source.parent.is_dir(): return {}
    pattern = re.compile('^' + re.escape(source.name).replace(re.escape('<UDIM>'), r'(1[0-9]{3})') + '$')
    return {int(match.group(1)): path for path in sorted(source.parent.iterdir())
            if path.is_file() for match in [pattern.match(path.name)] if match}


# A number in a file's name that may be a UDIM tile's: 1000 to 1999, standing alone.
_TILE = re.compile(r'(?<![0-9])(1[0-9]{3})(?![0-9])')


def udim_set(path):
    """The UDIM set a chosen file is one tile of: its path with <UDIM> in place of the tile's number, and the tile numbers
    found beside it (sorted), or None. The number is a stand-alone run of four digits from 1001 to 1999 in the file's name
    (body.1001.exr, body_1012.tx; never one inside a longer number); where the name has more than one such run, the one
    with the most tiles beside it. A set is two tiles or more: a file alone stays a file. Windows has no file named
    with <UDIM>: the pattern is the kit's (source_tiles), which finds the tiles by it."""
    path = Path(path)
    if '<UDIM>' in path.name or not path.parent.is_dir():
        return None
    best = None
    for match in _TILE.finditer(path.name):
        if not 1001 <= int(match.group(1)) <= 1999:
            continue
        pattern = path.parent / (path.name[:match.start()] + '<UDIM>' + path.name[match.end():])
        tiles = sorted(source_tiles(pattern))
        if len(tiles) >= 2 and int(match.group(1)) in tiles and (best is None or len(tiles) > len(best[1])):
            best = (pattern, tiles)
    if best is None:
        return None
    return str(best[0]).replace('\\', '/'), best[1]


def is_tile(path, pattern):
    """Whether a file is a tile of a UDIM set (a path with <UDIM> in it), by its name, as source_tiles finds them."""
    before, token, after = pattern.partition('<UDIM>')
    return bool(token) and re.fullmatch(re.escape(before) + '1[0-9]{3}' + re.escape(after), path.replace('\\', '/')) is not None


def same_image(paths):
    """Whether image files are one image to a graph: a file alone, or tiles of one UDIM set. Told from their names, as they are
    while they are dragged; udim_set looks beside the file for its tiles."""
    return len({(os.path.dirname(path), _TILE.sub('<UDIM>', os.path.basename(path))) for path in paths}) == 1


def folder_tiles(clips, scene_filename=None):
    """Modo's own UDIM set: an Image Folder whose images each carry their tile's number (udim), laid on by a layer
    whose Texture Locator has Use UDIM on (as an FBX import makes them). clips: (number, filename) for each image.
    Returns the set as the kit names a set everywhere, one path with <UDIM> in it, and its {number: path}. Where the
    images are not named by their numbers in one folder of their own (body_a.png at 1003, or more tiles of that name
    beside them than the set has), links to them named by their numbers are made in the cache (copies where a link
    cannot be made)."""
    tiles = {}
    for number, filename in clips:
        if not 1001 <= int(number) <= 1999:
            raise ValueError('a UDIM tile is numbered from 1001 to 1999, not %d' % int(number))
        path, _ = resolve_scene_source(filename, scene_filename)
        if not path.is_file():
            raise ValueError('missing image ' + str(path))
        tiles.setdefault(int(number), path)
    if not tiles:
        raise ValueError('the Image Folder has no images')
    patterns = {}
    for number, path in tiles.items():
        # The tile's number where it stands on its own in the name (not within a longer number).
        found = [m.start() for m in re.finditer('(?<![0-9])%d(?![0-9])' % number, path.name)]
        if len(found) != 1:
            patterns = None
            break
        k = found[0]
        pattern = path.parent.resolve() / (path.name[:k] + '<UDIM>' + path.name[k + 4:])
        patterns.setdefault(str(pattern).casefold(), pattern)
    if patterns and len(patterns) == 1:
        pattern = next(iter(patterns.values()))
        if set(source_tiles(pattern)) == set(tiles):
            return pattern, tiles
    suffixes = {path.suffix.lower() for path in tiles.values()}
    if len(suffixes) != 1:
        raise ValueError('the images of a UDIM set are of different file types')
    signature = sorted((n, str(p.resolve()), p.stat().st_size, p.stat().st_mtime_ns) for n, p in tiles.items())
    folder = cache_root() / 'Image Folders' / hashlib.sha256(repr(signature).encode()).hexdigest()[:32]
    folder.mkdir(parents=True, exist_ok=True)
    suffix = suffixes.pop()
    for number, path in tiles.items():
        target = folder / ('tile.%d%s' % (number, suffix))
        if target.is_file():
            continue
        staged = target.with_name(target.name + '.' + uuid.uuid4().hex + '.tmp')
        try:
            try:
                os.link(path, staged)
            except OSError:
                shutil.copyfile(path, staged)
            staged.replace(target)
        finally:
            if staged.exists():
                staged.unlink()
    return folder / ('tile.<UDIM>' + suffix), {n: folder / ('tile.%d%s' % (n, suffix)) for n in tiles}


def color_conversion(source, srgb=False, color_space=""):
    """How an image's colours are taken to the renderer's linear space, as prepare takes them: (its colour space, the
    converter's arguments for it, a key for what decides it). The same arguments serve maketx and oiiotool."""
    policy=_policy.get();space=color_rule(source) or color_space
    aliases={"(default)":"","(none)":"raw","Linear":"linear","lin_rec709":"linear","srgb_texture":"sRGB"}
    space=aliases.get(space,space)
    if not space:space="sRGB" if srgb else "raw"
    custom=space not in ("sRGB","linear","raw")
    config=policy.get("config","")
    if custom and (not config or not Path(config).is_file()):raise ValueError("An input OCIO config is required for color space "+space)
    config_key=(str(Path(config).resolve()),Path(config).stat().st_mtime_ns) if custom else None
    transform_key=(space,config_key,policy.get("linear_space","Linear Rec.709 (sRGB)"))
    args=['--colorconfig',config,'--colorconvert',space,policy.get('linear_space','Linear Rec.709 (sRGB)')] if custom else          ['--colorconvert','sRGB','linear'] if space=='sRGB' else []
    return space,args,transform_key


def _prepare(source, srgb=False, mipmaps=True, color_space="", light=False, native8=False):
    space,colour_args,transform_key=color_conversion(source,srgb,color_space)
    if '<UDIM>' in str(source):
        tiles = source_tiles(source)
        if not tiles:
            raise ValueError('No UDIM tiles found: ' + str(source))
        signature = [(n, str(p), p.stat().st_size, p.stat().st_mtime_ns) for n,p in sorted(tiles.items())]
        # A set kept 8-bit only where every tile is (MoonRay's gamma is the Image Map's, for the whole set).
        ways = {_kept_eight_bit(p, space, native8, light, mipmaps) for p in tiles.values()}
        kept = ways.pop() if len(ways) == 1 else ''
        digest = hashlib.sha256(repr((signature,transform_key,mipmaps)).encode()).hexdigest()
        cache = cache_root() / 'Textures' / (digest + kept)
        if kept == DATA8:
            # Made 32-bit float before (0.6.5.1 and older): the same values, taken as they are.
            older = cache.with_name(digest)
            if all(_made(older / ('tile.%d.tx' % tile)) for tile in tiles):
                return str(older/'tile.<UDIM>.tx')
        cache.mkdir(parents=True, exist_ok=True)
        from . import conversions
        for tile,path in tiles.items():
            target = cache / ('tile.%d.tx' % tile)
            if not target.is_file():
                def tile_work(path=path, target=target):
                    prepared = prepare(path, srgb, mipmaps, space, native8=bool(kept))
                    staged = target.with_name(target.name+'.'+uuid.uuid4().hex+'.tmp')
                    try:
                        shutil.copyfile(prepared, staged)
                        staged.replace(target)
                    finally:
                        if staged.exists(): staged.unlink()
                conversions.run(str(target), tile_work)
        return str(cache/'tile.<UDIM>.tx')

    source = Path(source).resolve()
    if source.suffix.lower()=='.tx' and space in ('raw','linear') and mipmaps:
        # Already a texture made for the renderer, and nothing to change in its colours: it is used as it is.
        return str(source)
    stat = source.stat()
    kept = _kept_eight_bit(source, space, native8, light, mipmaps)
    key_data = repr((str(source),stat.st_size,stat.st_mtime_ns,transform_key,'v5-monochrome'))
    older = hashlib.sha256(key_data.encode('utf-8')).hexdigest()
    if kept:
        key_data += '|' + kept[1:]
    if not mipmaps:
        key_data += '|no-mips'
    if light:
        key_data += '|light'
    key = hashlib.sha256(key_data.encode('utf-8')).hexdigest()
    cache = cache_root() / 'Textures'
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / (key + kept + '.tx')
    if target.is_file() and target.stat().st_size:
        return str(target)
    if kept == DATA8 and _made(cache / (older + '.tx')):
        # Made 32-bit float before (0.6.5.1 and older): the same values, taken as they are; nobody waits for them again.
        return str(cache / (older + '.tx'))
    # Where the runtime's maketx is (native.tool: the chosen runtime, then the kit's), its folder the runtime it runs in.
    converter = native.tool('maketx.exe')
    runtime = converter.parent
    def convert():
        staged = cache / (key + '-' + uuid.uuid4().hex + '.tx')
        _convert(args + ['-o', str(staged), str(source)], staged, target, source, runtime)
    # A grey image (red, green and blue alike throughout) as one channel: renderers read it grey in all three as before, and
    # XPU2 holds a third of it. Not an image that lights the scene (light): MoonRay's lights read its first channel into red
    # alone (Distribution.cc's flip into three channels), and a grey environment lit a tester's scene red.
    args = [str(converter), '--oiio', '--threads', '2', '-d', 'uint8' if kept else 'float', '--unpremult'] + ([] if light else ['--monochrome-detect'])
    if not mipmaps:
        args += ['--nomipmap']
    # Kept 8-bit: its values as they are, MoonRay turning sRGB ones linear as it reads them (native_gamma).
    args += [] if kept else colour_args
    # Inside a scene being written (conversions.together), alongside the scene's other textures.
    from . import conversions
    conversions.run(str(target), convert)
    return str(target)


def _convert(args, staged, target, source, runtime):
    try:
        result = subprocess.run(args, env=native.environment(runtime), stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, timeout=600,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if result.returncode or not staged.is_file():
            # A maketx Windows could not start prints nothing: which DLL it lacked, in its place (dll_check).
            from .dll_check import explain
            why = explain(result.returncode, args[0], native.environment(runtime).get('PATH')) if result.returncode else ''
            raise ValueError('Texture conversion failed for %s: %s' % (source.name, why or result.stdout[-1200:]))
        staged.replace(target)
    finally:
        if staged.exists():
            staged.unlink()


# What resolve_scene_source found, by what it was asked, for RESOLVED_FRESH seconds: each path made absolute takes Windows
# about 10 ms, and a reading of the Christmas Tree after every camera drag resolved its textures 38 times (0.38 s of
# Modo's thread, 2026-12-14). A texture relinked in Modo is asked by its new name.
RESOLVED_FRESH=5.0
_RESOLVED={}


def resolve_scene_source(filename,scene_filename=None):
    """Recover relocated directory suffixes only when exactly one match exists."""
    import time
    key=(str(filename),str(scene_filename) if scene_filename else None)
    held=_RESOLVED.get(key)
    # (As the last reading found it, where it did: known_files.)
    if held is not None and (time.monotonic()-held[0]<RESOLVED_FRESH or _KNOWN.get() and source_tiles(held[1][0])):
        return held[1]
    found=_resolve_scene_source(filename,scene_filename)
    if len(_RESOLVED)>=4096:_RESOLVED.clear()
    _RESOLVED[key]=(time.monotonic(),found)
    return found


def _resolve_scene_source(filename,scene_filename=None):
    text=str(filename).replace('\\','/')
    path=Path(text)
    folder=Path(scene_filename).parent if scene_filename else None
    direct=(folder/path) if folder and not path.is_absolute() else path
    if source_tiles(direct): return direct,False
    if folder is None: return direct,False
    parts=[p for p in text.split('/') if p and p not in ('.','..') and ':' not in p]
    candidates={}
    # Preserve at least the immediate parent directory, e.g. textures/body.png.
    # Do not recursively search drives or guess from a basename alone.
    for count in range(2,len(parts)+1):
        candidate=folder.joinpath(*parts[-count:])
        if source_tiles(candidate): candidates[str(candidate.resolve()).casefold()]=candidate
    if len(candidates)>1:
        raise ValueError('Ambiguous relocated texture; relink the image in Modo: '+str(filename))
    return (next(iter(candidates.values())),True) if candidates else (direct,False)


# What a graph's parameter names when it names an image: a file ending as an image does, or a set of <UDIM> tiles.
GRAPH_IMAGE_SUFFIXES=('.jpg','.jpeg','.png','.tif','.tiff','.exr','.hdr','.tga','.tx','.bmp','.psd','.webp','.dds')


def graph_image_value(value):
    """Whether a node's parameter value is an image's path."""
    if not isinstance(value,str) or not value.strip():return False
    lowered=value.strip().lower()
    return lowered.endswith(GRAPH_IMAGE_SUFFIXES) or '<udim>' in lowered


def image_folders(scene):
    """The folders a scene's image clips are found in, as they are resolved for rendering (resolve_scene_source): where
    a node graph's image that is nowhere else is looked for by its name (resolve_graph_image)."""
    from .host import channel
    folders=[]
    for clip in scene.items('videoStill',superType=False):
        filename=channel(clip,'filename','')
        if not filename:continue
        try:path,_=resolve_scene_source(filename,getattr(scene,'filename',None))
        except (ValueError,OSError):continue
        try:found=bool(source_tiles(path))
        except OSError:found=False
        if found and str(path.parent).casefold() not in [str(f).casefold() for f in folders]:folders.append(path.parent)
    return folders


def resolve_graph_image(filename,scene_filename=None,folders=()):
    """A node graph's image found: (its path, how) where how is None where it is where the graph says, 'relocated' where
    its last folders are found beside the scene (resolve_scene_source, as image clips are), and 'same name' where a file
    of its name is in exactly one of folders, the folders the scene's own images are in (image_folders); (None, why)
    where it is not found, or found in more than one of them."""
    try:
        path,recovered=resolve_scene_source(filename,scene_filename)
    except ValueError as exc:
        return None,str(exc)
    try:
        if source_tiles(path):return path,('relocated' if recovered else None)
    except OSError:
        pass
    name=Path(str(filename).replace('\\','/')).name
    if not name:return None,'no file name'
    matches={}
    for folder in folders:
        candidate=Path(folder)/name
        try:
            if source_tiles(candidate):matches[str(candidate).casefold()]=candidate
        except OSError:
            continue
    if len(matches)==1:return next(iter(matches.values())),'same name'
    if len(matches)>1:return None,'a file of its name is in more than one of the scene\'s image folders: '+', '.join(str(p.parent) for p in matches.values())
    return None,'not found'


def relink_graph(graph,scene_filename=None,folders=()):
    """The graph with each image a node names that is not where it says found as resolve_graph_image finds it: (the
    graph, a copy only where something changed, and [(node, parameter, old, new, how)])."""
    if not isinstance(graph,dict) or not isinstance(graph.get('nodes'),dict):return graph,[]
    changes=[]
    nodes=None
    for key,node in graph['nodes'].items():
        parameters=node.get('parameters') if isinstance(node,dict) else None
        if not isinstance(parameters,dict):continue
        for name,value in parameters.items():
            if not graph_image_value(value):continue
            found,how=resolve_graph_image(value,scene_filename,folders)
            if found is None or how is None:continue
            new=str(found).replace('\\','/')
            if nodes is None:nodes=dict(graph['nodes'])
            node=nodes[key]=dict(nodes[key]);node['parameters']=dict(node['parameters']);node['parameters'][name]=new
            changes.append((key,name,value,new,how))
    return (dict(graph,nodes=nodes) if nodes is not None else graph),changes


def missing_graph_images(graph,scene_filename=None,folders=()):
    """[(node, parameter, path as the graph has it, what it would be relinked to or None, how or why)] for each image a
    graph names that is not where it says: for Relink Images."""
    found=[]
    if not isinstance(graph,dict) or not isinstance(graph.get('nodes'),dict):return found
    for key,node in graph['nodes'].items():
        parameters=node.get('parameters') if isinstance(node,dict) else None
        if not isinstance(parameters,dict):continue
        for name,value in parameters.items():
            if not graph_image_value(value):continue
            path,how=resolve_graph_image(value,scene_filename,folders)
            if path is not None and how is None:continue
            found.append((key,name,value,None if path is None else str(path).replace('\\','/'),how))
    return found
