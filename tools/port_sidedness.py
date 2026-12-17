# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's material Double Sided, as Modo's own renderer has it (the user, 2026-12-16: follow Modo exactly;
tools/probe_cl_double_sided.py): a face whose back is toward the camera is not seen by the camera unless its material is
Double Sided, which Modo's materials are not by default, and it casts its shadow all the same.

MoonRay's single-sided geometry (side_type "force single-sided") turns back faces away from every ray, shadows too
(EmbreeAccelerator: backFaceCullingFilter on intersection and occlusion). Unless MoonRay is started with
MOONRAY_MODO_SIDEDNESS=0, a single-sided mesh's back faces are turned away from camera rays alone (a ray whose mask is
CAMERA, as the integrator's primary rays are), and shadow rays meet them: the kit writes side_type single-sided for the
meshes whose materials are not Double Sided (rdla.py, a mesh of both kinds split in two). With it 0 MoonRay is as its
source has it."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RT = ROOT / 'upstream/openmoonray/moonray/moonray/lib/rendering/rt'

HEADER_OLD = '''void backFaceCullingFilter(const RTCFilterFunctionNArguments* args);'''
HEADER_NEW = '''void backFaceCullingFilter(const RTCFilterFunctionNArguments* args);
// Modo: a single-sided face's back turned away from camera rays alone (tools/port_sidedness.py).
void modoCameraBackFaceFilter(const RTCFilterFunctionNArguments* args);
bool modoSidedness();'''

FILTER_OLD = '''void
skipOcclusionFilter(const RTCFilterFunctionNArguments* args)'''
FILTER_NEW = '''// Modo: a single-sided face's back is not seen by the camera, as Modo's Double Sided off has it; every other ray, shadows
// among them, meets it (tools/port_sidedness.py). Unless MOONRAY_MODO_SIDEDNESS=0.
bool
modoSidedness()
{
    static const bool on = [] {
        const char* value = std::getenv("MOONRAY_MODO_SIDEDNESS");
        return !value || value[0] != '0';
    }();
    return on;
}

void
modoCameraBackFaceFilter(const RTCFilterFunctionNArguments* args)
{
    int* valid = args->valid;
    unsigned int N = args->N;
    RTCRayN* rays = args->ray;
    RTCHitN* hits = args->hit;
    for (unsigned int index = 0; index < N; ++index) {
        if (valid[index] == 0) {
            continue;
        }
        if (RTCRayN_mask(rays, N, index) != scene_rdl2::rdl2::CAMERA) {
            continue;
        }
        float dotProduct =
            RTCRayN_dir_x(rays, N, index) * RTCHitN_Ng_x(hits, N, index) +
            RTCRayN_dir_y(rays, N, index) * RTCHitN_Ng_y(hits, N, index) +
            RTCRayN_dir_z(rays, N, index) * RTCHitN_Ng_z(hits, N, index);
        if (dotProduct >= 0.0f) {
            valid[index] = 0;
        }
    }
}

void
skipOcclusionFilter(const RTCFilterFunctionNArguments* args)'''

ACCEL_OLD = '''        if (geomMesh.getIsSingleSided() && !hasVolumeAssignment) {
            filterManager->addIntersectionFilter(&backFaceCullingFilter);
            filterManager->addOcclusionFilter(&backFaceCullingFilter);
        }'''
ACCEL_NEW = '''        if (geomMesh.getIsSingleSided() && !hasVolumeAssignment) {
            if (modoSidedness()) {
                // Modo: back faces turned away from the camera alone (tools/port_sidedness.py).
                filterManager->addIntersectionFilter(&modoCameraBackFaceFilter);
            } else {
                filterManager->addIntersectionFilter(&backFaceCullingFilter);
                filterManager->addOcclusionFilter(&backFaceCullingFilter);
            }
        }'''


def edit(path, pairs, marker):
    raw = path.read_bytes().decode('utf-8')
    crlf = '\r\n' in raw
    text = raw.replace('\r\n', '\n')
    if marker in text:
        print('already applied', path.name)
        return
    for old, new in pairs:
        if text.count(old) != 1:
            raise SystemExit('%s: expected one match for %r' % (path.name, old[:60]))
        text = text.replace(old, new)
    path.write_bytes((text.replace('\n', '\r\n') if crlf else text).encode('utf-8'))
    print('changed', path.name)


def main():
    edit(RT / 'IntersectionFilters.h', ((HEADER_OLD, HEADER_NEW),), 'modoCameraBackFaceFilter')
    edit(RT / 'IntersectionFilters.cc', ((FILTER_OLD, FILTER_NEW),), 'modoCameraBackFaceFilter')
    edit(RT / 'EmbreeAccelerator.cc', ((ACCEL_OLD, ACCEL_NEW),), 'modoCameraBackFaceFilter')


if __name__ == '__main__':
    main()
