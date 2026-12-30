# SPDX-License-Identifier: Apache-2.0
"""Resampled Kodak daylight C-41 data for dwVintageFilter. See NOTES.md.

Status M R/G/B densities span -2 to +2 in 0.1 log exposure steps relative
to the reference log10(lux seconds). Hold endpoints outside the plot.
Cyan/magenta/yellow forming log sensitivity at D-min + 0.2 is sampled
every 5 nm from 370 to 695 nm. None indicates no measured sensitivity.
"""
from math import exp, log10

# CIE D65, DOI 10.25039/CIE.DS.hjfjmt59, 370..695 nm.
D65=[52.0891,51.0323,49.9755,52.3118,54.6482,68.7015,82.7549,87.1204,91.486,92.4589,93.4318,
     90.057,86.6823,95.7736,104.865,110.936,117.008,117.41,117.812,116.336,114.861,115.392,
     115.923,112.367,108.811,109.082,109.354,108.578,107.802,106.296,104.79,106.239,107.689,
     106.047,104.405,104.225,104.046,102.023,100,98.1671,96.3342,96.0611,95.788,92.2368,
     88.6856,89.3459,90.0062,89.8026,89.5991,88.6489,87.6987,85.4936,83.2886,83.4939,83.6992,
     81.863,80.0268,80.1207,80.2146,81.2462,82.2778,80.281,78.2842,74.0027,69.7213,70.6652]

# IDs 3 to 5, following the original three menu entries.
STOCKS=(
    ('kodak-portra-400',-1.44,(
        [0.22,0.22263,0.22526,0.22917,0.2331,0.23701,0.24489,0.26185,0.28664,0.32487,0.36923,0.42003,0.47337,0.52418,0.57498,0.62671,0.67843,0.7305,0.78391,0.83598,0.88936,0.94334,0.99804,1.05139,1.10613,1.16111,1.21609,1.27212,1.32807,1.38405,1.44004,1.49699,1.55394,1.6106,1.66726,1.72454,1.78182,1.83977,1.89708,1.95565,2.01554],
        [0.6468,0.64813,0.65071,0.65467,0.65857,0.66377,0.673,0.6926,0.72129,0.76215,0.8091,0.86253,0.91978,0.97579,1.03179,1.08744,1.14309,1.19907,1.25505,1.30975,1.36446,1.4201,1.47576,1.53174,1.58641,1.64141,1.69641,1.75108,1.80576,1.86174,1.91642,1.97176,2.02513,2.07918,2.13322,2.1879,2.24261,2.29694,2.35128,2.40595,2.46062],
        [0.86737,0.86997,0.87387,0.87657,0.88446,0.90148,0.92764,0.96809,1.01758,1.0743,1.13548,1.19796,1.26045,1.32295,1.38545,1.44832,1.51118,1.57435,1.63752,1.70066,1.7638,1.8273,1.8908,1.9546,2.0184,2.08256,2.14672,2.21052,2.27433,2.33812,2.40191,2.46642,2.53024,2.59535,2.66046,2.7249,2.78933,2.85389,2.91901,2.98409,3.05049],
    ),(
        [None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,0.38403,0.45438,0.52577,0.60085,0.67146,0.73091,0.77747,0.80732,0.81936,0.80291,0.78282,0.77354,0.79688,0.89385,1.02291,1.14641,1.29153,1.48955,1.6939,1.86962,2.01348,2.09836,2.15963,2.22838,2.28985,2.33951,2.37607,2.39298,2.40085,2.3968,2.41412,2.51952,2.60953,2.59002,2.50336,2.17639,1.73326,1.23278,0.69941,None,None,None],
        [None,None,None,None,1.23604,1.4046,1.53369,1.55724,1.53384,1.49825,1.45448,1.42025,1.38898,1.35822,1.33365,1.32108,1.31818,1.3257,1.34084,1.35022,1.38683,1.4937,1.62635,1.75763,1.87825,1.9672,2.03464,2.07855,2.11447,2.15917,2.20643,2.25387,2.30699,2.37667,2.44501,2.50298,2.53507,2.51368,2.46663,2.41417,2.35011,2.29278,2.18692,1.92459,1.56938,1.13575,0.66667,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None],
        [None,None,1.72679,1.96168,2.18598,2.39945,2.5602,2.60132,2.59841,2.57731,2.55249,2.55383,2.55992,2.5594,2.55226,2.52805,2.50737,2.5116,2.52801,2.5724,2.58114,2.49053,2.31871,2.00781,1.67144,1.4211,1.1987,0.98982,0.77783,0.53303,0.27952,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None],
    )),
    ('kodak-ektar-100',-0.84,(
        [0.20861,0.21189,0.21517,0.21776,0.22148,0.22868,0.23988,0.25728,0.28227,0.31712,0.36165,0.4104,0.46072,0.51262,0.56626,0.62181,0.67937,0.73973,0.80352,0.86674,0.92906,0.98777,1.04408,1.09886,1.15295,1.20716,1.2623,1.3192,1.37521,1.42654,1.47813,1.53024,1.58206,1.63284,1.68183,1.72841,1.7721,1.81255,1.85292,1.89264,1.93235],
        [0.63406,0.636,0.63793,0.63927,0.6436,0.64929,0.66206,0.68131,0.70794,0.74405,0.79087,0.84524,0.90328,0.96233,1.02129,1.08187,1.14046,1.19905,1.25622,1.31425,1.3729,1.43193,1.49107,1.55007,1.60865,1.66656,1.72126,1.77465,1.82793,1.88035,1.93192,1.98267,2.03264,2.08185,2.13035,2.1782,2.22633,2.2732,2.32007,2.3663,2.41252],
        [0.84413,0.85845,0.86889,0.87022,0.87286,0.88593,0.90804,0.94581,0.99396,1.05452,1.11834,1.17423,1.23298,1.30842,1.3866,1.45157,1.51622,1.58074,1.64529,1.71007,1.77543,1.84149,1.90844,1.97646,2.04576,2.1132,2.18063,2.24706,2.31219,2.37496,2.43585,2.49511,2.55339,2.61158,2.66991,2.72932,2.79044,2.85352,2.91909,2.99072,3.06491],
    ),(
        [None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,0.19269,0.29532,0.35826,0.35703,0.65395,1.05319,1.35922,1.50969,1.59736,1.67365,1.7497,1.76459,1.76052,1.78253,1.80357,1.83699,1.89645,1.9472,1.99417,2.04847,2.04072,1.95369,1.75844,1.45044,1.21653,1.0484,0.91583,0.68265,0.29546],
        [None,None,None,None,None,0.83941,0.93845,0.971,0.94894,0.91721,0.86723,0.81631,0.77312,0.71042,0.64802,0.61373,0.61361,0.60636,0.61053,0.60833,0.60701,0.68413,0.83972,1.06432,1.21125,1.30166,1.3745,1.41805,1.456,1.50905,1.56071,1.62915,1.69457,1.74615,1.78865,1.8375,1.81928,1.78011,1.77688,1.74534,1.66304,1.63074,1.38152,0.90268,0.37026,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None],
        [None,None,1.0933,1.2951,1.54365,1.79014,1.9396,2.02449,2.04559,2.03581,2.01145,2.02785,2.04159,2.06084,2.08487,2.04956,2.02043,2.02423,2.06015,2.11291,2.15114,2.0878,1.78316,1.32933,0.78585,0.35235,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None],
    )),
    ('kodak-gold-200',-1.14,(
        [0.25047,0.25047,0.25249,0.25646,0.26192,0.26926,0.28196,0.30091,0.32617,0.35807,0.39649,0.44089,0.49038,0.54293,0.59679,0.65037,0.7038,0.75722,0.81075,0.86452,0.91868,0.97316,1.02766,1.08257,1.13775,1.19317,1.24881,1.30466,1.36067,1.41683,1.4723,1.52483,1.57099,1.61146,1.6473,1.67974,1.71007,1.73947,1.76899,1.79954,1.83044],
        [0.65588,0.65588,0.65819,0.6626,0.66952,0.67921,0.69636,0.72136,0.75304,0.79077,0.83371,0.88084,0.93095,0.98481,1.0413,1.09814,1.15521,1.21242,1.26965,1.32679,1.38373,1.44057,1.49762,1.55462,1.61142,1.66802,1.72443,1.78064,1.83665,1.89248,1.94718,1.99972,2.04741,2.08859,2.12336,2.15421,2.18318,2.21198,2.24176,2.27155,2.30136],
        [0.99011,0.99011,0.99157,0.97979,0.96445,0.96177,0.9745,0.99681,1.02666,1.06402,1.1088,1.16102,1.22119,1.28178,1.34199,1.40274,1.46495,1.52961,1.59794,1.67145,1.74019,1.79189,1.84391,1.90004,1.95951,2.02141,2.08473,2.14839,2.21131,2.27406,2.33592,2.39521,2.4491,2.49592,2.53574,2.57131,2.60471,2.63809,2.67282,2.70761,2.74238],
    ),(
        [None,None,None,None,0.34071,0.50243,0.61601,0.60298,0.53958,0.47503,0.40089,0.32551,0.24848,0.17448,0.11039,0.06167,0.02679,0.00858,0,0.00314,0.00003,0.00011,0.00019,0.00027,0.08469,0.1434,0.19475,0.24468,0.29371,0.34678,0.39568,0.42923,0.45925,0.49351,0.53129,0.57274,0.62337,0.69611,0.77306,0.82262,0.88909,1.02639,1.17437,1.28822,1.38375,1.45803,1.51949,1.57508,1.62967,1.69679,1.76375,1.81984,1.88103,1.96482,2.05471,2.14384,2.20527,2.21442,2.16621,1.9345,1.64778,1.40182,1.17058,0.99996,0.78998,None],
        [None,None,0.54127,0.71814,0.89017,1.08277,1.22762,1.24638,1.21743,1.17687,1.12625,1.07895,1.03162,0.97894,0.93604,0.9209,0.91805,0.91952,0.92375,0.91633,0.93567,1.0252,1.15284,1.31476,1.47177,1.58158,1.66203,1.71023,1.74956,1.80276,1.86425,1.93823,2.02088,2.10906,2.18301,2.22424,2.23599,2.21876,2.16427,2.06142,1.91986,1.7619,1.53409,1.14483,0.72011,0.37599,0.0479,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None],
        [0.85514,1.02272,1.1932,1.37075,1.56201,1.79332,1.99034,2.07934,2.11679,2.11023,2.0882,2.08118,2.08562,2.12436,2.15721,2.14028,2.12202,2.13471,2.17456,2.28861,2.35516,2.26157,2.05632,1.5389,0.98466,0.64268,0.38541,0.17781,0.00712,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None,None],
    )),
)

# The scene's R, G and B as reflectances that add up to white: a red that passes the long waves and a blue that passes the
# short ones, each with one smooth edge (nm, spread), and a green that is what the two leave. The four numbers are fitted so
# that under D65 the three are sRGB's own primaries (CIE 1931 2 degree observer, each channel within 0.021). Before,
# three Gaussians stood in for them whose red held 14.5% green: the green-sensitive layer took 15% of a pure red for its own,
# and every red came out orange.
RED_EDGE,BLUE_EDGE=(590.65,6.48),(489.07,9.6)

def primaries(nm):
    """How much of the light at a wavelength the scene's R, G and B each return."""
    red=1/(1+exp((RED_EDGE[0]-nm)/RED_EDGE[1]))
    blue=1/(1+exp((nm-BLUE_EDGE[0])/BLUE_EDGE[1]))
    return red,max(0.,1-red-blue),blue

# How much a layer's development holds back the layer beside it and the one beyond (interimage), in decades of exposure for
# each unit of density. This is what keeps a colour negative's colours apart, and Kodak's curves, exposed to grey, do not show
# it. From the gamma ratios of the more saturating of the two printing films measured in US 6,021,277, Table III (a layer's
# contrast exposed alone against its contrast in a grey: red 1.49, green 1.64, blue 1.50), the green layer lying between the others.
BESIDE,BEYOND=.445,.295
# Kodak does not publish it for these stocks. The share each has of that film's is chosen, inside the range of the two films
# measured (1.15 to 1.49, 1.42 to 1.64, 1.29 to 1.50): Portra natural, Gold between, Ektar the most vivid.
INTERIMAGE={'kodak-portra-400':.65,'kodak-ektar-100':1.,'kodak-gold-200':.8}

# The print's contrast for each layer. A negative's three layers rise at different rates (Kodak's curves: blue the steepest),
# and colour paper is made to answer them, so that greys print grey. These are fitted to that, over three stops under the
# reference to four over it, the green layer's (the contrast of the print, an artistic choice) kept. With 1.9 for all three,
# whites came out lavender on Portra and Ektar, and shadows olive.
CONTRAST={'kodak-portra-400':(1.924,1.9,1.674),'kodak-ektar-100':(1.921,1.9,1.659),'kodak-gold-200':(1.948,1.9,1.78)}

def exposure_row(sensitivity):
    """A layer's exposure to the scene's R, G and B under daylight, a grey's being one."""
    if len(sensitivity)!=len(D65):raise ValueError('Incomplete sensitivity')
    weights=[0.,0.,0.]
    for j,(s,light) in enumerate(zip(sensitivity,D65)):
        if s is None:continue
        for k,b in enumerate(primaries(370+5*j)):
            weights[k]+=light*10**s*b
    return [x/sum(weights) for x in weights]

def positive_curve(density,contrast):
    # Remove base and fog, then set reference exposure to 18% gray.
    # The highlight compression is an artistic choice.
    if len(density)!=41:raise ValueError('Incomplete characteristic curve')
    toe=min(density)
    def light(d):return 10**(contrast*(d-toe))-1.
    scale=(.18/.82)/light(density[20])
    row=[]
    for i,d in enumerate(density):
        x=0. if i<=density.index(toe) else light(d)*scale
        row.append(x/(1+x))
    if any(y<x for x,y in zip(row,row[1:])):raise ValueError('Nonmonotonic response')
    return row

def develop(rgb,index):
    """A linear colour as stock 3+index prints it, without grain or halation: film.isph's measured()."""
    name,_,density,sensitivity=STOCKS[index]
    near,far=(10*INTERIMAGE[name]*k for k in (BESIDE,BEYOND))
    def along(curve,u):
        u=min(max(u,0.),40.)
        i=min(39,int(u))
        return curve[i]+(u-i)*(curve[i+1]-curve[i])
    u=[min(max(20+10*log10(max(1.e-8,sum(a*b for a,b in zip(exposure_row(s),rgb)))/.18),0.),40.) for s in sensitivity]
    held=[[0,near,far],[near,0,near],[far,near,0]]
    return [along(positive_curve(density[i],CONTRAST[name][i]),
                  u[i]+sum(k*(along(density[j],u[i])-along(density[j],u[j])) for j,k in enumerate(held[i]) if k))
            for i in range(3)]

def stock_header(out):
    def array(rows):return '{'+','.join(f'{x:.10f}f' for row in rows for x in row)+'}'
    lines=['// SPDX-License-Identifier: Apache-2.0','// Generated from stocks.py',
           "// Each layer's exposure to R, G and B; its print and its density at 41 exposures; how much its development holds back",
           '// the layer beside it and the one beyond.',
           'struct FilmStock { float layers[9],prints[123],densities[123],beside,beyond; };',
           'static constexpr FilmStock stocks[]={']
    for name,ref,density,sensitivity in STOCKS:
        lines.append(f'// {name}, reference log H {ref}')
        lines.append('{'+',\n'.join([array([exposure_row(s) for s in sensitivity]),
                                     array([positive_curve(d,c) for d,c in zip(density,CONTRAST[name])]),array(density),
                                     ','.join(f'{INTERIMAGE[name]*k:.10f}f' for k in (BESIDE,BEYOND))])+'},')
    (out/'VintageStocks.h').write_text('\n'.join(lines+['};','']),encoding='utf8')
