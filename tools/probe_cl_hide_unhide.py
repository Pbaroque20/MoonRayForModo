# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: a tester's report (2026-12-14), "changes on the scene are not picked up by RT anymore. Like hiding meshes
using H and not visible in renders anymore. Even unhiding it doesn't help". Opens PROBE_SCENE and lists its meshes
(PROBE_OUT/meshes.json); with PROBE_HIDE (a name or a part of names, '|' between several) the scene is read whole and
written as the preview hands it to MoonRay and XPU2 (0-read.rdla/.rdlb), then the meshes named hidden as H hides them
(hide.sel) and the scene read again (1-hidden), then shown again (unhide) and read again (2-shown). Each reading after
the first is written whole and, where the kit can make one, as its change from the one before (NN-step.delta.rdla, with
Render Booleans let through as for XPU2, scene_delta.difference): what XPU2 would be sent. PROBE_OUT/hide.json says
which, and why a change could not be made."""
import json
import os
import pathlib
import time
import traceback
import lx

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\hide-unhide'))
out.mkdir(parents=True, exist_ok=True)
width, height = (int(v) for v in os.environ.get('PROBE_SIZE', '640x360').split('x'))
result = {'scene': os.environ.get('PROBE_SCENE'), 'steps': []}
try:
    began = time.perf_counter()
    lx.eval('!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
    result['open'] = round(time.perf_counter() - began, 1)
    import modo
    from moonray_modo import host, native, properties, rdla, rdlb, scene_delta, scene_settings
    scene = modo.Scene()
    meshes = sorted(((m.name, m.id, len(m.geometry.polygons)) for m in scene.items('mesh', superType=False)), key=lambda m: -m[2])
    (out / 'meshes.json').write_text(json.dumps(meshes, indent=0), encoding='utf-8')
    result['meshes'] = len(meshes)
    if os.environ.get('PROBE_HIDE'):
        native.booleans = lambda: True
        native.round_edges = lambda: True
        evaluated = scene_settings.complete(properties.scene_settings())['surface'] == 2
        result['evaluated'] = evaluated
        wanted = os.environ['PROBE_HIDE'].lower().split('|')
        hide = [m for m in meshes if any(w in m[0].lower() for w in wanted)]
        result['hidden'] = [m[0] for m in hide]
        before = {}

        def read(label):
            began = time.perf_counter()
            snap = host.snapshot(evaluated_geometry=evaluated)
            took = time.perf_counter() - began
            with rdlb.collecting() as sink:
                text = rdla.scene_text(snap, width, height, 4, 0.0, (out / 'main.exr').as_posix())
            binary = sink.payload() if sink.objects else b''
            entry = {'step': label, 'reading': round(took, 1), 'meshes': len(snap.get('meshes') or []),
                     'warnings': snap.get('warnings')}
            name = '%d-%s' % (len(result['steps']), label)
            (out / (name + '.rdla')).write_text(text, encoding='utf-8')
            if binary:
                (out / (name + '.rdlb')).write_bytes(binary)
            if 'text' in before:
                why = []
                delta = scene_delta.difference(before['text'], text, before['sink'].text_of, why=why, booleans=True)
                if delta is None:
                    entry['change'] = 'whole scene: ' + (why[0] if why else '?')
                else:
                    (out / (name + '.delta.rdla')).write_text(delta, encoding='utf-8')
                    entry['change'] = '%s delta, %d KB' % ('live' if scene_delta.live(delta) else 'values', len(delta) // 1000)
                    entry['delta_objects'] = [line.split('{')[0].strip() for line in delta.splitlines() if line.rstrip().endswith('{')][:20]
            before.update(text=text, sink=sink)
            result['steps'].append(entry)
        group = os.environ.get('PROBE_GROUP')
        if group:
            # Groups hidden with their children (visible allOff), as the tester's scene was saved: all shown first,
            # then PROBE_GROUP hidden and shown again by its channel, as the item list's eye does.
            for g in scene.items('groupLocator', superType=False):
                if g.channel('visible').get() == 'allOff':
                    g.channel('visible').set('default')
            held_group = next(g for g in scene.items('groupLocator', superType=False) if g.name == group)
        read('read')
        if group:
            held_group.channel('visible').set('allOff')
        else:
            for _, identity, _ in hide:
                lx.eval('select.item {%s} add' % identity)
            lx.eval('hide.sel')
        result['visible_after_hide'] = {m[0]: scene.item(m[1]).channel('visible').get() for m in hide}
        read('hidden')
        if group:
            held_group.channel('visible').set('default')
        else:
            lx.eval('select.drop item')
            for _, identity, _ in hide:
                lx.eval('select.item {%s} add' % identity)
            lx.eval('unhide')
        result['visible_after_unhide'] = {m[0]: scene.item(m[1]).channel('visible').get() for m in hide}
        read('shown')
        # What the reading's own test says of each shown again, and each parent's Render and Visible as it reads them.
        checks = {}
        for name, identity, _ in hide:
            item = scene.item(identity)
            chain, up = [], item
            while up is not None:
                chain.append([up.name, host.channel(up, 'render', '?'), host.channel(up, 'visible', '?'), up.channel('visible').get()])
                up = up.parent
            # Its mesh as the reading takes it (deformed, as rendered) and as modelled.
            deformed = modo.meshgeometry.MeshProvider.meshFromMeshChannel(item._item, 'deformed')
            checks[name] = {'render_visible': host.render_visible(item), 'chain': chain,
                            'deformed_polygons': deformed.PolygonCount(), 'base_polygons': len(item.geometry.polygons)}
        result['after_shown'] = checks
        result['mesh_ids_missing'] = []
        if os.environ.get('PROBE_SNAP_AGAIN') == '1':
            # Read once more, as it now stands, and which of the hidden ones are in it; and which meshes the reading
            # asked Modo for (MeshProvider.meshFromMeshChannel), and render_visible's answers within the reading.
            asked, answers, counts = [], {}, {}
            provider = modo.meshgeometry.MeshProvider
            real_from = provider.meshFromMeshChannel
            real_visible = host.render_visible

            def traced_from(item, *args, **kwargs):
                made = real_from(item, *args, **kwargs)
                try:
                    identity = lx.object.Item(item).Ident()
                    asked.append(identity)
                    counts[identity] = made.PolygonCount()
                except Exception as exc:
                    counts.setdefault('errors', []).append(str(exc))
                return made

            def traced_visible(item):
                answer = real_visible(item)
                answers[item.id] = answer
                return answer
            provider.meshFromMeshChannel = staticmethod(traced_from) if isinstance(provider.__dict__.get('meshFromMeshChannel'), staticmethod) else traced_from
            host.render_visible = traced_visible
            # The two filters after the reading's loop: which of the hidden ones go in and come out of each.
            from moonray_modo import extra_geometry
            wanted_ids = {identity for _, identity, _ in hide}
            filters = {}

            def ids_of(meshes):
                return sorted({str(m.get('identity', '')).split('|')[0] for m in meshes} & wanted_ids)
            real_fur, real_prototypes = extra_geometry.without_fur_bases, host.without_mesh_light_prototypes

            def traced_fur(meshes, extras, warnings):
                kept = real_fur(meshes, extras, warnings)
                filters['fur'] = {'in': len(ids_of(meshes)), 'out': len(ids_of(kept)), 'meshes_in': len(meshes)}
                return kept

            def traced_prototypes(meshes, prototypes):
                kept = real_prototypes(meshes, prototypes)
                filters['prototypes'] = {'in': len(ids_of(meshes)), 'out': len(ids_of(kept)), 'prototypes': len(prototypes)}
                return kept
            extra_geometry.without_fur_bases, host.without_mesh_light_prototypes = traced_fur, traced_prototypes
            # Inside the loop: vertex_maps.read (every mesh with polygons) and primitive_attributes.read (each mesh put in
            # the reading), by item.
            from moonray_modo import vertex_maps, primitive_attributes
            reached = {'maps': set(), 'appended': set()}
            real_maps, real_attributes = vertex_maps.read, primitive_attributes.read
            maps_of = {}

            def traced_maps(mesh, wanted):
                return real_maps(mesh, wanted)

            def traced_attributes(item, *args, **kwargs):
                try:
                    reached['appended'].add(item.id)
                except Exception:
                    pass
                return real_attributes(item, *args, **kwargs)
            primitive_attributes.read = traced_attributes
            # Every line of host._snapshot this reading runs (sys.settrace on that function alone).
            import sys
            lines_run = set()

            def tracer(frame, event, arg):
                if frame.f_code.co_name == '_snapshot' and frame.f_code.co_filename.endswith('host.py'):
                    def local(frame, event, arg):
                        if event == 'line':
                            lines_run.add(frame.f_lineno)
                        return local
                    return local
                return None
            sys.settrace(tracer)
            try:
                snap = host.snapshot(evaluated_geometry=evaluated)
            finally:
                sys.settrace(None)
                result['snapshot_lines'] = sorted(lines_run)
                provider.meshFromMeshChannel = real_from
                host.render_visible = real_visible
                extra_geometry.without_fur_bases, host.without_mesh_light_prototypes = real_fur, real_prototypes
                primitive_attributes.read = real_attributes
            result['filters'] = filters
            result['appended'] = {name: identity in reached['appended'] for name, identity, _ in hide}
            result['appended_count'] = len(reached['appended'])
            read_ids = {m['identity'].split('|')[0] for m in snap.get('meshes') or []}
            result['mesh_ids_missing'] = [name for name, identity, _ in hide if identity not in read_ids]
            result['traced'] = {name: {'asked': identity in asked, 'render_visible': answers.get(identity, 'not asked'),
                                       'polygons_in_reading': counts.get(identity)} for name, identity, _ in hide}
            result['traced_errors'] = counts.get('errors', [])[:5]
            result['meshes_in_reading_order'] = [m.get('name') for m in snap.get('meshes') or []][:5]
            result['traced_counts'] = {'asked': len(asked), 'visibility_answers': len(answers)}
except Exception:
    result['error'] = traceback.format_exc()
(out / 'hide.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
