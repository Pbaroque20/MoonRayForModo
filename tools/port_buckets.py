# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Install opt-in active tile telemetry; repeatable source patch, no renderer tests."""
from pathlib import Path
root=Path(__file__).resolve().parents[1]
base=root/'upstream/openmoonray/moonray/moonray'
p=base/'lib/rendering/rndr/RenderFramePasses.cc'
s=p.read_text(encoding='utf-8')
if 'ModoBucketScope' not in s:
    anchor='    const Pass &pass = driver->mTileWorkQueue.getPass(group.mPassIdx);'
    start=s.index('RenderDriver::renderTile(RenderDriver *driver,')
    index=s.index(anchor,start)
    s=s[:index]+"""    const auto& modoTile=(*driver->getTiles())[params.mTileIdx];
    ModoBucketScope modoBucket(tls->mThreadIdx,modoTile.mMinX,modoTile.mMinY,modoTile.mMaxX,modoTile.mMaxY);
"""+s[index:]
    s='#define MODO_BUCKET_IMPLEMENTATION\n#include "modo_bucket_tracker.h"\n'+s
    p.write_bytes(s.encode('utf-8'))
if '#define MODO_BUCKET_IMPLEMENTATION' not in s:
    s='#define MODO_BUCKET_IMPLEMENTATION\n'+s
    p.write_bytes(s.encode('utf-8'))
p=base/'cmd/raas_cmd/moonray/moonray.cc'
s=p.read_text(encoding='utf-8')
if '#include "modo_bucket_output.h"' not in s:
    s='#include "modo_bucket_output.h"\n'+s
if 'ModoBucketReporter modoTiles(' not in s:
    anchor='    renderContext.startFrame();'
    end='    // Inform the status line that we\'re done rendering.'
    assert s.count(anchor)==1 and s.count(end)==1
    s=s.replace('        modoBucketOutput("0",driver->getWidth(),driver->getHeight());\n','')
    s=s.replace(anchor,anchor+'\n    ModoBucketReporter modoTiles("0", driver->getWidth(), driver->getHeight());')
    s=s.replace(end,'    modoTiles.stop();\n'+end)
    p.write_bytes(s.encode('utf-8'))
s=s.replace('ModoBucketReporter modoTiles("0", driver->getWidth(), driver->getHeight());',
            'ModoBucketReporter modoTiles("0", driver->getWidth(), driver->getHeight(), renderContext);')
if s!=p.read_text(encoding='utf-8'):p.write_bytes(s.encode('utf-8'))
print('Active tile telemetry source enabled')

# The patch series now restores upstream TileScheduler.cc. Do not inject
# grouped CPU traversal into this file during a subsequent incremental build.
rndr = base / 'lib/rendering/rndr'
if ('modoCpuScheduler(' not in (rndr / 'RenderDriver.cc').read_text(encoding='utf-8')
        or 'modoBucketSize' in (rndr / 'TileScheduler.cc').read_text(encoding='utf-8')
        or 'modoPassPreview()->enabled.load() && modoGroupedTiles(true)' not in (rndr / 'RenderFrame.cc').read_text(encoding='utf-8')):
    raise RuntimeError('Apply the XPU scheduler patch with tools/apply_feature_patches.py before building')
