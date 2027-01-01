# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Builds xpu2_geom.dll (xpu2_geom.cc): MoonRay's own subdivision surface tessellation for XPU2, compiled with the very
flags MoonRay's build compiles its OpenSubdivMesh with, and linked against MoonRay's geometry library and what it links.

build_geom.py --source <MoonRayForModo checkout> --output <folder>   (writes <folder>/xpu2_geom.dll and build.json)"""
import argparse
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / 'tools'))
from xpu2_rdl_index_probe import block  # noqa: E402
from fallback import environment  # noqa: E402
from reference_runtime import sha  # noqa: E402

# MoonRay's subdivision surface, whose tessellate subd_keep.h runs with a net's tables kept.
SUBDIVISION = 'upstream/openmoonray/moonray/moonray/lib/rendering/geom/prim/OpenSubdivMesh.cc'
TOKENS = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|[{}]', re.S)


def definition(text, head):
    """The one definition of a source that starts a line with these words, up to its closing brace (and semicolon)."""
    if text.count('\n' + head) != 1:
        raise RuntimeError('MoonRay\'s OpenSubdivMesh.cc has not one ' + head.replace('\n', ' '))
    start, depth = text.index('\n' + head) + 1, 0
    for token in TOKENS.finditer(text, start):
        depth += {'{': 1, '}': -1}.get(token.group(), 0)
        if token.group() == '}' and not depth:
            return text[start:token.end()] + (';' if text[token.end():token.end() + 1] == ';' else '')
    raise RuntimeError(head + ' has no end')


def kept_source(text):
    """What subd_keep.h takes of MoonRay's OpenSubdivMesh.cc (Apache-2.0, DreamWorks Animation LLC): the types tessellate
    works with, the library's own functions declared, and tessellate as KeptMesh::tessellateKept, the statements that make
    a net's tables taking the kept ones. Every one of them is looked for: a MoonRay that changed them stops the build."""
    text = text.replace('\r\n', '\n')
    declared = [definition(text, 'void\n' + name + '(').split('\n{', 1)[0] + ';' for name in
                ('generatePatchCvs', 'evalLimitSurface', 'generatePrimVarCvs', 'evalLimitAttributes')]
    made = definition(text, 'void\nOpenSubdivMesh::tessellate(')
    for old, new in (
            ('OpenSubdivMesh::tessellate(', 'KeptMesh::tessellateKept(KeptNets& nets,\n                           '),
            ('    bool noTessellation = mMeshResolution <= 1;\n',
             '    bool noTessellation = mMeshResolution <= 1;\n'
             '    KeptNet& kept = nets.of(*this, *mControlMeshData, *mFaceVaryingAttributes, pRdlLayer, hasTextureSt, noTessellation);\n'),
            (' tessellationFactors = computeSubdTessellationFactor(', ' tessellationFactors = kept.factors(*this, mControlMeshData->mVertices, mAdaptiveError, mMeshResolution, '),
            ('    SubdTopologyIdLookup topologyIdLookup(', '    const SubdTopologyIdLookup& topologyIdLookup = kept.lookup(-1, '),
            ('    std::vector<SubdQuadTopology> quadTopologies = generateSubdQuadTopology(',
             '    const std::vector<SubdQuadTopology>& quadTopologies = kept.quads(*this, -1, '),
            ('        SubdTopologyIdLookup fvarTopologyIdLookup(',
             '        const SubdTopologyIdLookup& fvarTopologyIdLookup = kept.lookup(attributeBuffer.mChannel, '),
            ('        std::vector<SubdQuadTopology> fvarQuadTopologies = generateSubdQuadTopology(',
             '        const std::vector<SubdQuadTopology>& fvarQuadTopologies = kept.quads(*this, attributeBuffer.mChannel, '),
            ('    stats.mMemoryUsed += limitSurfaceSamples.size() * sizeof(LimitSurfaceSample);\n',
             '    stats.mMemoryUsed += limitSurfaceSamples.size() * sizeof(LimitSurfaceSample);\n'
             '    kept.placesOf(limitSurfaceSamples, nets.placing);\n'),
            ('    OpenSubdiv::Far::TopologyRefiner* refiner = createTopologyRefiner(',
             '    const bool refined = kept.refined(tessellatedVertexLookup.getMaxEdgeResolution());\n'
             '    OpenSubdiv::Far::TopologyRefiner* refiner = refined ? kept.refiner.get() : createTopologyRefiner('),
            ('        refiner->RefineUniform(', '        if (!refined) refiner->RefineUniform('),
            ('        refiner->RefineAdaptive(', '        if (!refined) refiner->RefineAdaptive('),
            ('    const OpenSubdiv::Far::PatchTable* patchTable = OpenSubdiv::Far::PatchTableFactory::Create(',
             '    const OpenSubdiv::Far::PatchTable* patchTable = refined ? kept.patches.get() : OpenSubdiv::Far::PatchTableFactory::Create('),
            ('    std::vector<DisplacementFootprint> displacementFootprints;\n',
             '    if (!refined) kept.refinedTo(refiner, patchTable, tessellatedVertexLookup.getMaxEdgeResolution());\n\n'
             '    std::vector<DisplacementFootprint> displacementFootprints;\n'),
            ('    delete refiner;\n    delete patchTable;\n', '    kept.bytes = kept.size();\n')):
        if made.count(old) != 1:
            raise RuntimeError('MoonRay\'s tessellate has not one ' + old.strip())
        made = made.replace(old, new)
    return '\n\n'.join((
        '// Made by build_geom.py out of MoonRay\'s OpenSubdivMesh.cc.\n// Copyright 2023-2024 DreamWorks Animation LLC\n// SPDX-License-Identifier: Apache-2.0',
        definition(text, 'namespace {'),
        'namespace moonray {\nnamespace geom {\nnamespace internal {\n\nusing scene_rdl2::math::Vec2f;\nusing namespace mcrt_common;\nusing namespace shading;\n\n'
        'static constexpr size_t sTextureStFVarChannel = 0;',
        definition(text, 'class FaceVaryingAttributes'),
        definition(text, 'static OpenSubdiv::Far::TopologyRefiner*\ncreateTopologyRefiner('),
        *(definition(text, 'struct ' + name) for name in ('PatchCV', 'TextureCV', 'PrimVarCV', 'LimitSurfaceSample', 'DisplacementFootprint')),
        *declared, made, '} // namespace internal\n} // namespace geom\n} // namespace moonray\n'))


def build_geom(source, out, isa='avx'):
    source, out = Path(source).resolve(), Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    root = source / 'build/native-renderer-avx'
    ninja = (root / 'build.ninja').read_text(encoding='utf-8')
    compiled = block(ninja, 'build moonray/lib/rendering/geom/CMakeFiles/rendering_geom.dir/prim/OpenSubdivMesh.cc.obj:')
    linked = block(ninja, 'build bin/librendering_geom.dll moonray/lib/rendering/geom/librendering_geom.dll.a:')
    compiler = source / 'toolchain/msys64/ucrt64/bin/g++.exe'
    flags = [f for f in shlex.split(' '.join(compiled[k] for k in ('DEFINES', 'FLAGS', 'INCLUDES'))) if f != '-Drendering_geom_EXPORTS']
    # Use the same MoonRay geometry ABI in both processes. Only XPU2's own
    # tessellator changes instruction set. Keep the session's rounding rules.
    flags += [{'avx':'-mno-avx2','avx2':'-mavx2'}[isa], '-mno-fma', '-fno-fast-math', '-ffp-contract=off']
    libs = [str(root / 'moonray/lib/rendering/geom/librendering_geom.dll.a')]
    libs += [v if v.startswith('-') else str((root / v).resolve()) for v in shlex.split(linked['LINK_LIBRARIES'])]
    mesh = source / SUBDIVISION
    (out / 'moonray_subd_kept.inc').write_text(kept_source(mesh.read_text(encoding='utf-8')), encoding='utf-8', newline='\n')
    dll = out / 'xpu2_geom.dll'
    cmd = [str(compiler), *flags, '-I' + str(out), '-shared', str(HERE / 'xpu2_geom.cc'), '-o', str(dll), *libs]
    r = subprocess.run(cmd, env=environment(compiler.parent, out), capture_output=True, text=True, timeout=900,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    (out / 'compile.log').write_text(r.stdout + r.stderr, encoding='utf-8')
    report = {'isa': isa, 'status': 'passed' if r.returncode == 0 and dll.is_file() else 'failed',
              'sources': {str(p): sha(p) for p in (HERE / 'xpu2_geom.cc', HERE / 'xpu2_geom.h', HERE / 'subd_keep.h', HERE / 'subd_recipe.h', mesh)}}
    if report['status'] == 'passed':
        report['dll_sha256'] = sha(dll)
    else:
        report['error'] = (r.stderr or r.stdout)[-2000:]
    (out / 'build.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    return report


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--source', required=True)
    p.add_argument('--output', required=True)
    a = p.parse_args()
    print(json.dumps(build_geom(a.source, a.output), indent=2))
