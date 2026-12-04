# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Soak suite: every output the plugin offers (stage A, in a test Modo).

    $env:MOONRAY_SOAK_SUITE = 'outputs'; python tools/launch_gui_probe.py probe_gui_soak.py --timeout 1800
    python tools/soak/judge_outputs.py test-results/soak/outputs --moonray <runtime> --xpu2 <runtime-xpu2>

One grid (tools/soak/grid.py), one frame, each cell a ball on a tile with its own material:
  - suite_materials' toggles at their frame-2 values (read from tools/soak/suite_materials.py, not run);
  - a glass ball, an emissive ball, a ball with subsurface, a ball under a point light of its own, and a furry ball (Modo's
    Fur material, grown by the kit as curves: the hair).
Every output turned on in the Render item's settings: each of MoonRay's AOVs (options.AOVS; PBR validity is a diagnostic
that takes every other output's place, left to its preference), a Cryptomatte, every light path expression preset
(outputs.PRESETS), five light path expressions that split every camera path by its first event (they must add up to
the beauty), a material AOV, visibility, custom depth/normal/position/alpha/motion outputs (one half float, one with the
closest filter), a deep EXR, and every MoonLightIPR AOV (moonlightipr_aovs.LISTED).

grid.capture() reads the scene as host.snapshot() gives it, without the Render item's settings (scene_setup.configure),
so its 'form' capture has the alpha output alone. This suite captures 'form' (for judge.py's beauty checks) and then its
own scenes, configured as the preview window and Export configure them, as three variants of the one frame:
  outputs     every output in one EXR, Cryptomatte in it, and the deep EXR beside it (frame_1__outputs.rdla/.json);
  multipart   Multi-Part EXR, with the Cryptomatte of each category where the runtime has categories;
  cryptofile  Cryptomatte in Its Own File.
Each RDLA writes its files as frame_1__<variant>_moonray*.exr; judge_outputs.py gives each engine copies of its own.
outputs_expect.json: the outputs asked for, the Cryptomatte manifests and each cell's mattes, the camera's height and
the kit's switches as they stood in Modo."""
import ast
import json
import pathlib
import sys
import traceback

sys.path.insert(0, str(pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\tools\soak')))
import grid  # noqa: E402
import lx  # noqa: E402
import modo  # noqa: E402

FRAME = 1
# Cells whose surface is see-through (tile and ball share the material): left out of the checks that need an opaque cell.
SEE_THROUGH = ('transmission', 'refraction_index', 'dissolve', 'glass_ball')
# Cells of their own: name, channels over suite_materials' BASE.
EXTRA = [
    ('glass_ball', {'tranAmt': 1.0, 'diffAmt': 0.0, 'specAmt': 0.04, 'reflAmt': 0.0, 'rough': 0.0, 'refIndex': 1.5}),
    ('emissive_ball', {'radiance': 4.0, 'lumiCol.R': 1.0, 'lumiCol.G': 0.8, 'lumiCol.B': 0.5}),
    ('subsurface_ball', {'subsAmt': 1.0, 'subsCol.R': 0.9, 'subsCol.G': 0.4, 'subsCol.B': 0.3, 'subsDist': 0.2}),
    ('point_light', {}),
    ('hair', {'diffCol.R': 0.35, 'diffCol.G': 0.2, 'diffCol.B': 0.1}),
]
# Modo's luminous intensity is the material's 'radiance' channel (host.py reads emission_amount from it); suite_materials'
# 'lumi' is set as that here. UNVERIFIED that 'lumi' is no channel of Modo's: if it is one, this changes nothing.
RENAMED = {'lumi': 'radiance'}
# Light path expressions that split every path from the camera by its first event (MoonRay's LPE events: R reflection,
# T transmission, D diffuse, G glossy, S mirror; L a light, the environment among them; O emission): their sum is the beauty.
PARTITION = [
    ('lp_reflect_diffuse', 'C<RD>.*[<L.>O]'),
    ('lp_reflect_glossy', 'C<RG>.*[<L.>O]'),
    ('lp_reflect_mirror', 'C<RS>.*[<L.>O]'),
    ('lp_transmit', 'C<T.>.*[<L.>O]'),
    ('lp_seen', 'C[<L.>O]'),
]
# Custom outputs of the other kinds (outputs.KINDS), each as a user adds it in the Outputs dialog. 'attribute' and
# 'attribute_color' need a vertex map the shapes carry and are not covered.
OTHERS = [
    {'name': 'mat_roughness', 'kind': 'material', 'expression': 'roughness'},
    {'name': 'visibility_all', 'kind': 'visibility'},
    {'name': 'custom_depth_closest', 'kind': 'depth', 'filter': 5},
    {'name': 'custom_normal', 'kind': 'normal'},
    {'name': 'custom_position', 'kind': 'position'},
    {'name': 'custom_alpha_half', 'kind': 'alpha', 'precision': 1},
    {'name': 'custom_motion', 'kind': 'motion'},
]


def materials_constants():
    """suite_materials' BASE, TEXT_BASE and TOGGLES, read from its source (importing it would run its grid)."""
    tree = ast.parse((pathlib.Path(grid.__file__).resolve().parent / 'suite_materials.py').read_text(encoding='utf-8'))
    found = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) \
                and node.targets[0].id in ('BASE', 'TEXT_BASE', 'TOGGLES'):
            found[node.targets[0].id] = ast.literal_eval(node.value)
    return found


def base(cell, constants, extra=None):
    for k, v in dict(constants['BASE'], **(extra or {})).items():
        grid.set_channel(cell.material, RENAMED.get(k, k), v, cell.errors)
    for k, v in constants['TEXT_BASE'].items():
        grid.set_channel(cell.material, k, v, cell.errors)


def add_fur(g, cell):
    """Modo's Fur material in the cell's material group (as tools/probe_cl_fur_guides.py makes one): fibres a little apart,
    short, so that the hair is cheap."""
    group = cell.material.parent
    before = {i.id for i in g.scene.iterItems()}
    lx.eval('select.item {%s} set' % group.id)
    lx.eval('shader.create furMaterial')
    fur = next(i for i in g.scene.iterItems() if i.id not in before and i.type == 'furMaterial')
    for key, value in (('dist', 0.02), ('length', 0.08), ('width', 0.5), ('strays', 0.0)):
        grid.set_channel(fur, key, value, cell.errors)
    return fur


def add_point_light(g, cell):
    light = g.scene.addItem('pointLight', name='soak_point_light')
    modo.LocatorSuperType(light).position.set((cell.centre[0], 1.8, cell.centre[1]))
    grid.set_channel(light, 'radiance', 20.0, cell.errors)
    return light


def build(g):
    constants = materials_constants()
    for name, channels in constants['TOGGLES']:
        c = g.cell(name, frames=(FRAME,), check='renders', group='material',
                   meta={'channels': channels, 'see_through': name in SEE_THROUGH})
        if c.material is not None:
            base(c, constants, channels)
    for name, channels in EXTRA:
        c = g.cell(name, frames=(FRAME,), check='renders', group='output',
                   meta={'channels': channels, 'see_through': name in SEE_THROUGH, 'fur': name == 'hair'})
        if c.material is None:
            continue
        base(c, constants, channels)
        try:
            if name == 'hair':
                add_fur(g, c)
            elif name == 'point_light':
                add_point_light(g, c)
        except Exception:
            c.errors.append(traceback.format_exc(limit=3))


def custom_entries():
    from moonray_modo import outputs
    entries = [{'name': 'crypto_object', 'kind': 'cryptomatte', 'category': 'object', 'depth': 6}]
    entries += [{'name': n, 'kind': 'lpe', 'expression': e} for n, e in PARTITION]
    entries += [{'name': n, 'kind': 'lpe', 'expression': e} for _, n, e in outputs.PRESETS]
    entries += [dict(e) for e in OTHERS]
    return outputs.values(entries)


def outputs_on(g):
    """Every output on in the Render item's settings, as Render Settings' ticks and the Outputs dialog store them."""
    from moonray_modo import moonlightipr_aovs, options, properties
    settings = properties.scene_settings()
    settings['aovs'] = [k for k in options.AOVS if k != 'pbr_validity']
    settings['custom_aovs'] = custom_entries()
    settings['moonlightipr_aovs'] = [key for _, key, _ in moonlightipr_aovs.LISTED]
    settings['deep'] = dict(settings.get('deep') or {}, enabled=True)
    properties.write(g.scene.renderItem, settings)


def written_outputs(scene):
    """The outputs the RDLA writes for a scene, as rdla._scene_text works them out: (key, channel, source, kind, precision)."""
    from moonray_modo import cryptomatte, native, options, outputs
    selected = list(scene.get('aovs', ['alpha']))
    if 'alpha' in selected and native.camera_light_lpe():
        selected.append('environment_background')
    if native.pbr_validity():
        selected = ['pbr_validity']
    found = [{'key': k, 'channel': options.AOVS[k][2], 'source': 'aov', 'kind': k, 'precision': 0} for k in dict.fromkeys(selected)]
    if cryptomatte.enabled(scene):
        found.append({'key': 'object_id', 'channel': 'modo_object_id', 'source': 'object_id', 'kind': 'object_id', 'precision': 0})
    for v in outputs.values(scene.get('custom_aovs', [])):
        found.append({'key': v['name'], 'channel': v['name'], 'source': 'custom', 'kind': v['kind'], 'precision': v['precision'],
                      'expression': v.get('expression', ''), 'category': v.get('category'), 'part': v.get('part', '')})
    return found


def cell_mattes(g, manifests):
    """Each cell's mattes in each category's manifest: by its item for objects and assets, by its tag for materials."""
    found = {}
    for category, manifest in manifests.items():
        found[category] = {}
        for c in g.cells:
            if not c.items:
                continue
            item, tag = c.items[0].id, 'soak_' + c.name
            if category == 'material':
                keys = [k for k in manifest if k == tag or k.endswith('[%s]' % tag)]
            else:
                keys = [k for k in manifest if k == item or k.endswith('[%s]' % item)]
            found[category][c.name] = keys
    return found


def capture_outputs(g):
    """The frame as the preview window configures it (scene_setup), in three variants, and what the judge expects."""
    from moonray_modo import cryptomatte, host, native, outputs, rdla, scene_setup
    lx.eval('select.time %f' % g.seconds(FRAME))
    snapshot = host.snapshot()
    scene_setup.configure(snapshot, scene_setup.values())
    runtime = native.default_runtime()
    categories = bool(runtime and native.supports_crypto_categories(runtime))
    w, h = g.resolution
    plain_exr = {'compression': 1, 'dwa_level': 85.0, 'multipart': False, 'cryptomatte_file': False}
    variants = {}
    for name in ('outputs', 'multipart', 'cryptofile'):
        stem = 'frame_%d__%s' % (FRAME, name)
        target = g.out / (stem + '_moonray.exr')
        scene = dict(snapshot)
        scene.pop('_deep_file', None)
        record = {'output': target.name, 'deep': None, 'crypto_file': None, 'multipart': False, 'categories': ['object']}
        try:
            if name == 'outputs':
                scene['deep'] = dict(scene.get('deep') or {'format': 0, 'curvature': 45.0, 'z': 2.0, 'volume': 10}, enabled=True)
                scene['_deep_file'] = (g.out / (stem + '_moonray.deep.exr')).as_posix()
                record['deep'] = stem + '_moonray.deep.exr'
            else:
                scene.pop('deep', None)
            if name == 'multipart':
                scene['exr'] = dict(plain_exr, multipart=True)
                record['multipart'] = True
                if categories:
                    custom = outputs.with_cryptomatte(scene.get('custom_aovs', []), 'material', True)
                    scene['custom_aovs'] = outputs.with_cryptomatte(custom, 'asset', True)
                    scene['_crypto_categories'] = True
                    record['categories'] = ['object', 'material', 'asset']
                else:
                    g.report['errors'].append('multipart: the runtime %s has no Cryptomatte categories; the object category alone' % runtime)
            if name == 'cryptofile':
                scene['exr'] = dict(plain_exr, cryptomatte_file=True)
                record['crypto_file'] = pathlib.Path(cryptomatte.own_file(target)).name
            text = rdla.scene_text(scene, w, h, g.samples, 0.0, str(target))
            (g.out / (stem + '.rdla')).write_text(text, encoding='utf-8')
            record['outputs'] = written_outputs(scene)
            if name == 'outputs':
                kept = {k: v for k, v in scene.items() if not k.startswith('_')}
                (g.out / (stem + '.json')).write_text(json.dumps(kept, default=grid.plain))
            g.report['captured'].append({'frame': FRAME, 'path': name})
        except Exception:
            record['error'] = traceback.format_exc(limit=4)
            g.report['errors'].append('variant %s: %s' % (name, record['error']))
        variants[name] = record
    manifests = {}
    for category in ('object', 'material', 'asset'):
        try:
            manifests[category] = cryptomatte.snapshot_manifest(snapshot, category)
        except Exception:
            g.report['errors'].append('manifest %s: %s' % (category, traceback.format_exc(limit=3)))
    expect = {'frame': FRAME, 'variants': variants, 'manifests': manifests, 'cell_mattes': cell_mattes(g, manifests),
              'camera_height': g.height, 'spacing': g.spacing, 'samples': g.samples, 'runtime': str(runtime),
              'switches': {k: bool(getattr(native, k)()) for k in ('premultiplied_exr', 'camera_light_lpe', 'glass_alpha', 'pbr_validity')},
              'moonlightipr_aovs': list(snapshot.get('moonlightipr_aovs') or scene_setup.values().get('moonlightipr_aovs') or [])}
    (g.out / 'outputs_expect.json').write_text(json.dumps(expect, indent=1, default=str), encoding='utf-8')


g = grid.Grid('outputs', columns=6)
try:
    build(g)
    outputs_on(g)
    g.capture('form')
    capture_outputs(g)
except Exception:
    g.report['errors'].append(traceback.format_exc())
g.finish()
