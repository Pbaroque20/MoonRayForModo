# SPDX-License-Identifier: Apache-2.0
"""Source for the Modo selector and the native, immutable lens tables.

Lengths are in each patent's original units. Normalize once at the D line.
Each row gives radius, gap to next surface, index, Abbe number, clear radius.
An optional sixth field gives q for polynomial sag h²/(2R) + q h⁴.
See experiments/dwVintageCamera/NOTES.md for the stop, barrel and transmission assumptions.
"""
from math import inf, sqrt
from pathlib import Path
from typing import NamedTuple

class Mount(NamedTuple):
    field_radius: float = 24.   # mm to cover the frame corner
    min_focus: float = 500.     # mm from the film
    reflectance: float | None = None  # per air/glass surface, otherwise Fresnel

# Three feet on the focusing scale. The coating loss is an estimate.
tlr_mount=Mount(field_radius=40.,min_focus=914.4,reflectance=.015)

# Base for the 120 mm study, after Altman and von Halla US3057260.
tlr_triplet=(
    (40.2,9.2,1.70,56.,18.5),
    (1330.,6.3,1.,0.,18.5),
    (-82.1,5.,1.65,34.,14.5),
    (37.7,9.,1.,0.,14.5),
    (155.,9.,1.73,51.,17.5),
    (-64.6,0.,1.,0.,17.5),
)

# 85 mm only. Qualitative fit to the adapted Ciro-Flex photographs in
# experiments/dwVintageCamera/NOTES.md, not a factory prescription.
# Shorter air gaps and a steeper rear positive element retain a narrow
# highlight rim while letting fine detail soften off axis. The clear
# apertures limit oblique bundles without clipping the axial f/3.5 cone.
ciro_triplet=(
    (40.2,9.2,1.70,56.,15.),
    (1330.,5.7,1.,0.,15.),
    (-82.1,5.,1.65,34.,14.),
    (37.7,7.5,1.,0.,14.),
    (132.,9.,1.73,51.,15.5),
    (-64.6,0.,1.,0.,15.5),
)

# Stable scene IDs. Append new entries without renumbering existing scenes.
# name, focal length, fastest f-number, blades, surfaces before stop,
# stop position, prescription (Helios uses the separate fitted file),
# optional mounting and coating data.
models=(
    ('Helios-44-2',58.6,2.,8,5,19.3,None),
    # Taylor US568052, series V, figure 12. Convert convex/concave
    # notation to positive radius for centers on the film side.
    ('Cooke Triplet V',35.,7.7,12,4,.058,(
        (.1457,.0299,1.6114,56.3,.0675),
        (-1.013,.0038,1.,0.,.0675),
        (-.5593,.0046,1.5482,45.7,.0635),
        (.1327,.0895,1.,0.,.0635),
        (10.12,.0183,1.6114,56.3,.0675),
        (-.6975,0.,1.,0.,.0675))),
    # Merte and Wandersleb US1849681, example I.
    ('Tessar',50.,4.5,10,4,13.3,(
        (23.4,4.3,1.58315,59.3,13.),
        (inf,2.3,1.,0.,13.),
        (-81.3,2.5,1.58215,42.,11.7),
        (22.4,5.5,1.,0.,11.7),
        (-322.,.6,1.58215,42.,12.),
        (27.6,4.7,1.6711,47.3,12.),
        (-48.3,0.,1.,0.,12.))),
    # Bertele US1998704, example I, scaled to a portrait focal length.
    ('Sonnar',85.,2.,12,6,40.2,(
        (57.,8.,1.6185,60.5,27.),
        (146.3,.4,1.,0.,26.),
        (36.2,10.,1.6711,47.3,24.),
        (110.,6.,1.4645,65.7,24.),
        (-300.,6.8,1.6890,31.2,21.),
        (23.7,15.,1.,0.,16.5),
        (200.,2.,1.5647,55.8,21.),
        (30.7,12.,1.6711,47.3,21.),
        (-152.64,0.,1.,0.,21.))),
    # Goerz and von Hoegh, US528155 fig. 3. Concave cemented R2.
    ('Dagor',32.,8.,12,4,19.251,(
        (45.835,7.334,1.61310,56.38,18.),
        (-54.324,1.833,1.56804,52.05,18.),
        (19.858,4.584,1.51497,55.77,14.5),
        (49.088,11.,1.,0.,14.5),
        (-49.088,4.584,1.51497,55.77,14.5),
        (-19.858,1.833,1.56804,52.05,14.5),
        (54.324,7.334,1.61310,56.38,18.),
        (-45.835,0.,1.,0.,18.))),
    # Petzval portrait, von Rohr / Conrady prescription (IOP table 1.1).
    ('Petzval Portrait',100.,3.5,14,3,27.,(
        (52.9,5.8,1.517,60.,15.5),
        (-41.4,1.5,1.575,41.5,15.5),
        (436.2,46.6,1.,0.,15.5),
        (104.8,2.2,1.575,41.5,13.5),
        (36.8,.7,1.,0.,13.5),
        (45.5,3.6,1.517,60.,13.5),
        (-149.5,0.,1.,0.,13.5))),
    # Richter US2031792, Fig. 1, symmetric 100 degree design.
    ('Topogon',24.,6.3,10,4,11.45,(
        (11.25,4.44,1.6201,60.4,10.65),
        (16.55,0.02,1,0,10.65),
        (9.094,0.5,1.7172,29.5,6.9),
        (7.35,12.98,1,0,6.8),
        (-7.35,0.5,1.7172,29.5,6.8),
        (-9.094,0.02,1,0,6.9),
        (-16.55,4.44,1.6201,60.4,10.65),
        (-11.25,0,1,0,10.65))),
    # Tronnier US2645156, five-element Heliar type.
    ('Heliar',75.,3.5,14,5,.19537,(
        (0.30809,0.07702,1.6511,58.6,0.17),
        (-0.89346,0.01849,1.60266,38.4,0.17),
        (5.80308,0.03512,1,0,0.17),
        (-0.8063,0.01849,1.64282,45.4,0.132),
        (0.28344,0.07179,1,0,0.132),
        (inf,0.01849,1.58241,40.6,0.155),
        (0.32195,0.0727,1.69347,53.5,0.159),
        (-0.52991,0,1,0,0.159))),
    # Lowenthal US2703037. The stop is in the long air gap.
    ('Lowenthal Telephoto',135.,4.5,12,3,12.,(
        (24.21,5.5,1.541,59.8,12.3),
        (-46.3,1.5,1.689,30.9,12.3),
        (182.75,32.6,1,0,12.3),
        (-14.16,1.5,1.541,59.8,10),
        (-95.01,0.9,1,0,10),
        (-124.2,2.5,1.689,30.9,10),
        (-30.37,0,1,0,10))),
    # Angenieux US2649022 Table I. R1 and R11 fitted to f=100, BFL=105.
    ('Retrofocus',35.,2.5,8,6,124.5,(
        (147.20364545,6.33,1.6145,59.8,76),
        (84.06,93.18,1,0,67),
        (114.4,9.12,1.6243,46.8,34),
        (-415.25,0.51,1,0,34),
        (69.18,11.22,1.6226,53,30),
        (237.45,9.12,1,0,30),
        (-93.48,4.3,1.6141,37,24),
        (50.54,10.13,1,0,24),
        (404.42,2.28,1.6287,35.3,24),
        (38.74,16.2,1.6391,55.8,24),
        (-53.39938969,0,1,0,24))),
    # K. Hyakumura, Olympus US4130349, Embodiment 3.
    ('JP Retrofocus',35.,2.8,6,4,0.816,(
        (1.3386,0.0473,1.51112,60.48,0.53),
        (0.4211,0.3375,1,0,0.399),
        (0.6631,0.3716,1.72,50.25,0.36),
        (-1.3343,0.1295,1,0,0.3),
        (-0.5614,0.0453,1.74077,27.79,0.26),
        (1.264,0.0431,1,0,0.1955),
        (-0.7151,0.0556,1.755,52.35,0.29),
        (-0.4181,0.0042,1,0,0.29),
        (2.2636,0.0665,1.7725,49.6,0.35),
        (-1.7224,0,1,0,0.35))),
    # S. Tsuji, Canon US4247171, Embodiment 2.
    ('JP Fast Gauss',50.,1.4,8,6,0.400047,(
        (0.75437,0.1007,1.7725,49.6,0.395),
        (4.31973,0.00304,1,0,0.385),
        (0.46219,0.09318,1.6968,55.5,0.35),
        (0.70497,0.0334,1,0,0.34),
        (1.21525,0.02757,1.64769,33.8,0.308),
        (0.31404,0.28968,1,0,0.251),
        (-0.33807,0.02715,1.7552,27.5,0.26),
        (-2.35029,0.11973,1.7725,49.6,0.308),
        (-0.53811,0.00941,1,0,0.308),
        (-3.49558,0.08327,1.7725,49.6,0.313),
        (-0.61732,0.0029,1,0,0.313),
        (2.44248,0.0387,1.7725,49.6,0.32),
        (-12.46751,0,1,0,0.32))),
    # Y. Takahashi, Asahi US3817603, Table 1.
    ('JP Double Gauss',55.,1.8,6,6,34.37,(
        (139.28,6.99,1.816,46.8,33),
        (-16328.5,0.19,1,0,33),
        (44.89,7.99,1.816,46.8,29),
        (94.93,5.17,1,0,29),
        (205.55,4.73,1.72825,28.3,24),
        (34.83,18.98,1,0,21),
        (-38.37,4.82,1.6668,33.1,22),
        (728.12,9.01,1.816,46.8,24),
        (-52.83,0.19,1,0,24),
        (460.21,5.53,1.816,46.8,27),
        (-109.11,0,1,0,27))),
    # S. Matsui, Nippon Kogaku US4303314, Embodiment 1.
    ('JP Compact Telephoto',105.,2.8,8,6,33.5,(
        (41,5.3,1.61272,58.6,20.75),
        (298.19,0.75,1,0,20.2),
        (29.92,9.8,1.62041,60.3,19.3),
        (71.72,1.8,1,0,18.8),
        (149.221,4.5,1.71736,29.5,16.5),
        (19.836,29.4,1,0,16.5),
        (71,2,1.74077,27.7,18),
        (227.07,0,1,0,18))),
    # E. Glatzel, US3958864, example 20. Aspheric front of component VI.
    ('DE Aspheric Wide',28.,2,8,11,2.355,(
        (3.69309,0.085974,1.713,53.85,0.95),
        (0.99881,0.450561,1,0,0.85),
        (-5.49747,0.396119,1.69895,30.06,0.68),
        (-2.24026,0.14172,1,0,0.65),
        (0.93354,0.067124,1.78831,47.37,0.56),
        (0.63618,0.320987,1,0,0.525),
        (1.06005,0.318496,1.744,44.77,0.5),
        (-0.79246,0.245433,1.60342,38.02,0.44),
        (1.77608,0.070917,1,0,0.42),
        (-6.91419,0.137889,1.717,47.99,0.4),
        (-1.53242,0.310259,1,0,0.395),
        (-0.65771,0.049539,1.80518,25.43,0.415),
        (97.41345,0.03475,1,0,0.4),
        (-3.5711,0.116893,1.63854,55.38,0.41,-0.2853254),
        (-0.78609,0.008084,1,0,0.41),
        (-4.64307,0.153137,1.78831,47.37,0.46),
        (-0.9094,0,1,0,0.46))),
    # E. Tronnier and J. Eggert, Voigtlaender US3176582, numerical example.
    ('DE Compact Triplet',45.,2.8,6,4,26.3,(
        (42.81,7.476,1.65844,50.84,21),
        (-7013.04,10.241,1,0,21),
        (-60.91,2.969,1.6727,32.23,15.6),
        (41.27,11.265,1,0,15.6),
        (167.23,6.799,1.691,54.8,21),
        (-47.56,0,1,0,21))),
    # K.-H. Behrens and E. Glatzel, Zeiss US3874771, Table 5.
    ('DE Extended Gauss',50.,1.4,8,6,0.396,(
        (0.88904,0.101821,1.717,47.99,0.405),
        (5.77321,0.001177,1,0,0.385),
        (0.43607,0.097113,1.78831,47.37,0.348),
        (0.68124,0.031782,1,0,0.329),
        (0.94172,0.023739,1.68893,31.17,0.31),
        (0.30648,0.285453,1,0,0.251),
        (-0.34637,0.022954,1.7283,28.68,0.265),
        (7.48043,0.102998,1.78831,47.37,0.298),
        (-0.60714,0.005689,1,0,0.302),
        (-1.74852,0.087696,1.78831,47.37,0.32),
        (-0.565,0.00255,1,0,0.32),
        (3.29359,0.056698,1.744,44.77,0.32),
        (-2.61616,0,1,0,0.32))),
    # G. Knetsch, Leitz US3601474 / DE1936895. Three cemented pairs.
    ('DE Compound Triplet',80.,2.8,10,3,0.164,(
        (0.40218,0.1007,1.69282,49.45,0.218),
        (-0.5998,0.0325,1.5991,38.98,0.211),
        (6.40992,0.0724,1,0,0.204),
        (-0.53278,0.0474,1.8114,31.02,0.173),
        (-0.26701,0.0345,1.69416,30.92,0.174),
        (0.34854,0.0372,1,0,0.15),
        (1.18706,0.0889,1.62767,36.51,0.184),
        (0.37699,0.0738,1.7548,39.54,0.173),
        (-0.674,0,1,0,0.175))),
    # 120 roll film, nominal 6 × 6 format. The 120 mm version is hypothetical.
    ('US TLR Triplet',85.,3.5,10,4,24.,ciro_triplet,tlr_mount),
    ('US TLR Triplet (scaled)',120.,3.5,10,4,25.,tlr_triplet,tlr_mount),
)
labels={f'{name} {f:g} mm f/{n:g}':i for i,(name,f,n,*_) in enumerate(models)}

def header(out:Path):
    # The fitted Helios has ten surfaces. Other prescriptions carry their
    # own counts, including the seventeen interfaces of the DE wide angle.
    capacity=max(len(model[6]) if model[6] else 10 for model in models)
    lines=['''// SPDX-License-Identifier: Apache-2.0
// Generated by profiles.py
#pragma once
#include <limits>
#include <stdexcept>
namespace helios {
inline constexpr int maxSurfaces='''+str(capacity)+''';
struct Surface { double z,r,nd,vd,quartic=0; };
struct Profile {
    double focal,wide,stopZ,transmission;
    int count,split,blades;
    Surface surfaces[maxSurfaces];
    double clearRadius[maxSurfaces];
    double fieldRadius=24,minFocus=500;
    constexpr double length()const{return surfaces[count-1].z;}
};
inline constexpr Profile profiles[]={''']
    for name,focal,wide,blades,split,stop,rows,*mounts in models:
        mount,=mounts or (Mount(),)
        if not (0<mount.field_radius<inf and 0<mount.min_focus<inf):
            raise ValueError('Invalid mount for '+name)
        lines.append('// '+name)
        if rows is None:
            # The output tree may contain an old fit. Read only the
            # reviewed prescription next to this file.
            lines += [f'{{{focal},{wide},{stop},.82,10,{split},{blades},{{',
                      Path(__file__).with_name('prescription.inc').read_text(encoding='utf8').split('\n',1)[1].rstrip(),  # but its license line
                      '},{14.75,14.75,13.85,13.85,10.55,10.7,12.35,12.35,12.35,12.35}},']
            continue
        if not (0<split<len(rows) and rows[split-1][2]==rows[-1][2]==1
                and 4<=blades<=16 and blades%2==0):
            raise ValueError('Invalid profile '+name)
        if any(len(row) not in (5,6) or not 0<row[4]<abs(row[0]) for row in rows):
            raise ValueError('Invalid clear radius for '+name)
        # The iris must fit between both surfaces, including their rims.
        def sag(i):
            r,_,_,_,clear,*q=rows[i]
            if q:return clear**2/(2*r)+q[0]*clear**4
            return clear*clear/(r*(1+sqrt(1-(clear/r)**2)))
        before=sum(row[1] for row in rows[:split-1])
        after=before+rows[split-1][1]
        if not before+max(0.,sag(split-1))<stop<after+min(0.,sag(split)):
            raise ValueError('Iris intersects glass for '+name)
        x,slope,n,trans=1.,0.,1.,1.
        for r,gap,nd,*_ in rows:
            slope=(n*slope-(nd-n)*x/r)/nd
            x+=gap*slope
            loss=((nd-n)/(nd+n))**2
            if mount.reflectance is not None and (n==1 or nd==1):
                loss=mount.reflectance
            trans*=1-loss
            n=nd
        scale=-focal*slope
        lines.append(f'{{{focal},{wide},{stop*scale},{trans},{len(rows)},{split},{blades},{{')
        z=0.
        for r,gap,nd,vd,clear,*q in rows:
            curvature='std::numeric_limits<double>::infinity()' if r==inf else repr(r*scale)
            # q has dimensions of inverse length cubed.
            fourth=','+repr(q[0]/scale**3) if q else ''
            lines.append(f'    {{{z*scale},{curvature},{nd},{vd}{fourth}}},')
            z+=gap
        limits=f',{mount.field_radius},{mount.min_focus}' if mounts else ''
        lines.append('},{'+','.join(str(row[4]*scale) for row in rows)+'}'+limits+'},')
    lines.append('''};
inline const Profile& profile(int id){
    if(id<0 || id>=int(sizeof(profiles)/sizeof(profiles[0])))
        throw std::runtime_error("Unknown VintageCamera lens_model");
    return profiles[id];
}
} // namespace helios
''')
    (out/'vintage_profiles.h').write_bytes('\n'.join(lines).encode('utf8'))
