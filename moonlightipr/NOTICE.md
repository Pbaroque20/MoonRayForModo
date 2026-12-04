# MoonLightIPR

MoonLightIPR is a GPU preview renderer created by Raphael Tobar for MoonRay for Modo.

- **Licence.** MoonLightIPR is released under the Apache License 2.0 (from release 0.6; MIT before); see [LICENSE](LICENSE).
  Copyright (c) 2026 Raphael Tobar.
- **Not affiliated with DreamWorks.** MoonLightIPR is not a DreamWorks Animation product. It is not
  part of MoonRay or OpenMoonRay, and is not affiliated with, sponsored by or endorsed by
  DreamWorks Animation LLC. "MoonRay" and "DreamWorks" are trademarks of their owners and are
  used here only to say what MoonLightIPR previews.
- **Not DreamWorks' Moonlight.** DreamWorks Animation's earlier in-house renderer was called
  Moonlight. MoonLightIPR is unrelated to it and shares none of its code; the IPR in the name
  (interactive preview rendering) is there to keep the two apart.
- **What it is to MoonRay.** MoonLightIPR is a separate program with its own path tracer. It reads
  the scene the plugin prepares for MoonRay and aims to look like MoonRay's render of it, so that
  a preview can be trusted; final frames come from MoonRay. MoonRay itself is distributed by
  DreamWorks Animation under the Apache License 2.0, and that licence and its notices continue to
  apply to MoonRay.
- **MoonRay's velvet tables.** The two tables MoonLightIPR's fuzz (velvet) lobe reads, in
  `src/device/velvet_tables.h`, are taken unchanged from OpenMoonRay (`BsdfFabricVelvet.ispc` and
  `VelvetAlbedoTable.isph`), Copyright 2023-2024 DreamWorks Animation LLC. They are under the Apache License 2.0,
  as MoonLightIPR is, and keep DreamWorks' copyright and licence notice in that file; the Apache License 2.0 is
  installed with MoonRay's runtime in `licenses/`. They are used so that the preview's velvet matches MoonRay's.
- **MoonRay's glitter tables.** The two tables of glitter flakes' average saturation and value by hue and hue variation,
  in `src/glitter_tables.h`, are taken unchanged from OpenMoonRay (`HueVariationTables.isph`), Copyright 2023-2024
  DreamWorks Animation LLC, under the Apache License 2.0 as the velvet tables are. MoonLightIPR's glitter code
  (`src/glitter_host.h` and the glitter part of `src/device/kernel.cu`) is written to follow OpenMoonRay's Glitter,
  Worley noise and stochastic flakes lobe, so that the preview's metallic flakes fall where MoonRay's do.
- **OpenQMC.** The samples a path draws come from OpenQMC's Owen-scrambled Sobol sampler, whose headers are kept
  unchanged in `third_party/openqmc` (version 0.7.1). Copyright Contributors to the OpenQMC Project, under the
  Apache License 2.0, with NVIDIA's covenant not to assert patents; both are installed beside MoonLightIPR in
  `licenses/`. They keep their own licences.
- **ISPC Texture Compressor.** Textures are compressed for the graphics card by Intel's ISPC Texture Compressor
  (`upstream/ISPCTextureCompressor`, commit 79ddbc9), its `ispc_texcomp.cpp` and `kernel.ispc` compiled unchanged into
  the session. Copyright 2016-2019 Intel Corporation, under the MIT License; its text is in the kit, in
  `licenses/ISPCTextureCompressor-LICENSE.txt`.
- **What it is built on.** MoonLightIPR runs on NVIDIA OptiX and CUDA, which remain under NVIDIA's
  own licences; their notices are installed beside MoonLightIPR in `licenses/`.
