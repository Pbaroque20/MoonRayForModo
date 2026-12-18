# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Rotation motion blur about the turn's own axis, not about each part's origin.

A mesh with use_rotation_motion_blur (and every moving instance) is placed over the shutter by MotionTransform::eval:
its two transforms decomposed, the turn slerped, and the translation lerped. The part therefore turns about its own
origin while that origin slides along the straight line between its two places. For a part whose origin lies on the
axle that is the arc; for one modelled with its origin elsewhere (a wheel's rim, spokes and hub) the origin cuts the
chord while the part turns about it, and the part swings out of place: at a 1/50 s shutter a rim turning 91 degrees flew
off to one side of its tyre (the user, 2026-12-17: "why are the tires glitching out").

Any motion of a rigid part between two places is a turn about one axis and a slide along it (Chasles). With
MOONRAY_MODO_ROTATION_AXIS not 0 (the plugin's preference "Rotation blur about the turn's axis", on by default),
initialize() finds the point of the part's own space that moves least between the shutter's two transforms (a point on
that axis, the nearest to its origin: least squares, held toward the origin where the part only slides), and eval()
places the part so that that point slides along its straight line while the part turns about it. A part that only
moves is placed as before. With it 0, as MoonRay has it. Running it again changes nothing."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HEADER = ROOT / 'upstream/openmoonray/moonray/moonray/lib/rendering/geom/prim/MotionTransform.h'

EDITS = [
    ('''#include <scene_rdl2/common/math/Math.h>
''', '''#include <scene_rdl2/common/math/Math.h>

#include <algorithm>
#include <cmath>
#include <cstdlib>
'''),
    ('''    Mat43 eval(float t) const
    {
        MNRY_ASSERT(isMotion());
        return scene_rdl2::math::slerp(mMotionData.mComponent0,
                                       mMotionData.mComponent1,
                                       mSampleStart + t * mSampleDelta).combined();
    }
''', '''    Mat43 eval(float t) const
    {
        MNRY_ASSERT(isMotion());
        const float time = mSampleStart + t * mSampleDelta;
        Mat43 xform = scene_rdl2::math::slerp(mMotionData.mComponent0,
                                              mMotionData.mComponent1,
                                              time).combined();
        // Modo: turned about the turn's axis, its pivot sliding along its line (tools/port_rotation_axis.py).
        if (mMotionData.mPivoted) {
            const scene_rdl2::math::Vec3f& q = mMotionData.mPivot;
            const scene_rdl2::math::Vec3f turned = q.x * xform.l.vx + q.y * xform.l.vy + q.z * xform.l.vz;
            xform.p = (1.0f - time) * mMotionData.mWorld0 + time * mMotionData.mWorld1 - turned;
        }
        return xform;
    }

    /// Modo: whether moving parts turn about the turn's axis (MOONRAY_MODO_ROTATION_AXIS not 0). Read once.
    static bool modoRotationAxis()
    {
        static const bool on = [] {
            const char *value = std::getenv("MOONRAY_MODO_ROTATION_AXIS");
            return !value || value[0] != '0';
        }();
        return on;
    }
'''),
    ('''            } else {
                mState = State::INITIALIZED_MOTION;
                mMotionData = MotionData(sample0, sample1);
            }
''', '''            } else {
                // Modo: the point the turn is about, found before the samples are let go (they share its memory).
                const Mat43 xform0 = mUninitializedData.mSample0;
                const Mat43 xform1 = mUninitializedData.mSample1;
                mState = State::INITIALIZED_MOTION;
                mMotionData = MotionData(sample0, sample1);
                if (modoRotationAxis()) {
                    mMotionData.findPivot(xform0, xform1);
                }
            }
'''),
    ('''        MotionData(const scene_rdl2::math::XformComponent3f& c0,
                   const scene_rdl2::math::XformComponent3f& c1) :
            mComponent0(c0),
            mComponent1(c1) {}
    public:
        scene_rdl2::math::XformComponent3f mComponent0;
        scene_rdl2::math::XformComponent3f mComponent1;
    };
''', '''        MotionData(const scene_rdl2::math::XformComponent3f& c0,
                   const scene_rdl2::math::XformComponent3f& c1) :
            mComponent0(c0),
            mComponent1(c1),
            mPivoted(false),
            mPivot(0.0f, 0.0f, 0.0f),
            mWorld0(0.0f, 0.0f, 0.0f),
            mWorld1(0.0f, 0.0f, 0.0f) {}

        /// Modo (tools/port_rotation_axis.py): the point q of the part's own space that moves least between its two
        /// transforms, q L0 + p0 and q L1 + p1 (row vectors): the least squares solution of q (L1 - L0) = p0 - p1, held
        /// toward the origin, which for a turn is the point of its axis nearest the origin. Not used where the part
        /// does not turn (its linear parts the same): it is then placed as before.
        void findPivot(const Mat43& x0, const Mat43& x1)
        {
            const scene_rdl2::math::Vec3f rows0[3] = {x0.l.vx, x0.l.vy, x0.l.vz};
            const scene_rdl2::math::Vec3f rows1[3] = {x1.l.vx, x1.l.vy, x1.l.vz};
            double d[3][3], dp[3];
            double size = 0.0;
            for (int i = 0; i < 3; ++i) {
                for (int j = 0; j < 3; ++j) {
                    d[i][j] = double(rows1[i][j]) - double(rows0[i][j]);
                    size = std::max(size, std::fabs(double(rows0[i][j])));
                }
                dp[i] = double(x1.p[i]) - double(x0.p[i]);
            }
            // A = D D^T, b = -D dp: the normal equations of min |q D + dp|.
            double a[3][3], b[3];
            double trace = 0.0;
            for (int k = 0; k < 3; ++k) {
                b[k] = 0.0;
                for (int i = 0; i < 3; ++i) {
                    a[k][i] = 0.0;
                    for (int j = 0; j < 3; ++j) a[k][i] += d[k][j] * d[i][j];
                }
                for (int j = 0; j < 3; ++j) b[k] -= d[k][j] * dp[j];
                trace += a[k][k];
            }
            // Hardly any turn: placed as before.
            if (!(trace > 1e-10 * std::max(size * size, 1e-30))) return;
            const double hold = 1e-7 * trace;
            for (int k = 0; k < 3; ++k) a[k][k] += hold;
            const double det = a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1])
                             - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
                             + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0]);
            if (!std::isfinite(det) || det == 0.0) return;
            double q[3];
            for (int c = 0; c < 3; ++c) {
                double m[3][3];
                for (int r = 0; r < 3; ++r)
                    for (int k = 0; k < 3; ++k) m[r][k] = (k == c) ? b[r] : a[r][k];
                q[c] = (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
                      - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
                      + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0])) / det;
                if (!std::isfinite(q[c])) return;
            }
            mPivot = scene_rdl2::math::Vec3f(float(q[0]), float(q[1]), float(q[2]));
            mWorld0 = mPivot.x * x0.l.vx + mPivot.y * x0.l.vy + mPivot.z * x0.l.vz + x0.p;
            mWorld1 = mPivot.x * x1.l.vx + mPivot.y * x1.l.vy + mPivot.z * x1.l.vz + x1.p;
            mPivoted = true;
        }
    public:
        scene_rdl2::math::XformComponent3f mComponent0;
        scene_rdl2::math::XformComponent3f mComponent1;
        // Modo (tools/port_rotation_axis.py): the point turned about, and where it stands at the two transforms.
        bool mPivoted;
        scene_rdl2::math::Vec3f mPivot;
        scene_rdl2::math::Vec3f mWorld0;
        scene_rdl2::math::Vec3f mWorld1;
    };
'''),
]


def main():
    text = HEADER.read_bytes().decode('utf-8')
    crlf = '\r\n' in text
    text = text.replace('\r\n', '\n')
    changed = False
    for old, new in EDITS:
        if new in text:
            continue
        if text.count(old) != 1:
            raise SystemExit('MotionTransform.h: expected one match for %r' % old[:60])
        text = text.replace(old, new)
        changed = True
    if changed:
        HEADER.write_bytes((text.replace('\n', '\r\n') if crlf else text).encode('utf-8'))
    print(('patched ' if changed else 'already patched ') + HEADER.name)


if __name__ == '__main__':
    main()
