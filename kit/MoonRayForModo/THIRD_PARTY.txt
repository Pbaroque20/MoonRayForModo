# Third-party components

The plugin's original project code is licensed under the Apache License 2.0 (see `LICENSE` and `NOTICE`; up to release 0.5.7.1 it was MIT). It uses
Modo's installed `lx`, `lxifc`, `lxu`, `modo`, and PySide2 APIs. No Foundry binaries are included in the plugin ZIP. The
geometry adapter, `bin/MoonRayGeometry.lx`, compiles the Modo SDK's C++ wrapper code (`native-modo`; the SDK itself is
supplied by the user and not included), and the SDK's notice ships beside it as `bin/SDK-NOTICE.txt`: Copyright (c)
2008-2022 The Foundry Group LLC, under a permissive license whose text that file holds.

MoonRay is a separate open-source project under Apache-2.0:
https://github.com/OpenMoonRay/openmoonray

For local testing, a community native Windows binary archive was downloaded from:
https://github.com/scrubjay/YUpBlender/releases/tag/v5.3-yup-alpha

Asset: `openmoonray_win64_runtime.zip`
Size: 456503125 bytes
Published SHA-256, verified against the downloaded file:
`863393434dee030218b7b9bd1ab5038b9af51309f33d00e90b67985da26302a2`

This historical community runtime is not included in the plugin distribution. It includes multiple
third-party dependencies and must retain their applicable license notices if
redistributed. No provenance or official support claim is made for the community
build. A checksum match verifies the downloaded release asset, not its correctness
or compatibility. It failed the real render test on this computer.

Thanks to scrubjay for publishing that community Windows build of MoonRay with YUpBlender; it helped the early
testing of this plugin. None of its code or files are part of the plugin or of its runtime, which is built from
the OpenMoonRay sources listed below.

The source-port patches reference OpenMoonRay files bearing Apache-2.0 notices;
those notices are retained. Upstream source checkouts and downloads are excluded
from the plugin package.

The independent source build additionally uses official ISPC v1.31.0 runtime
sources, whose BSD license is retained in `upstream/ispc-runtime/LICENSE.txt`,
log4cplus REL_2_1_2 and Random123 v1.14.0 with their source license files intact.
Pinned origins and checksums are recorded in `patches/native-windows/sources.json`.
MSYS2/UCRT64 compiler and library packages remain in `toolchain/msys64`, together
with their installed license files under the relevant `share/licenses` directories.
The compiler toolchain is not included in the kit ZIP. Runtime dependency DLLs are supplied in the separate runtime ZIP.
The development release packages the separately built native source-port outputs with staged dependencies and their license notices.

XPU development uses official NVIDIA CUDA 12.8 components and OptiX 7.6 headers.
Pinned archive checksums and the OptiX Git commit are in
`patches/native-windows/xpu-sources.json`. NVIDIA licenses remain in their local
component directories and staged XPU runtime `licenses` folder. They are not
relicensed under the plugin's license. No NVIDIA binaries are committed to this repo.

## Release packages

The runtime release asset contains the native Windows build of MoonRay made from the OpenMoonRay sources above, not
the historical community archive described above. Plugin source and the geometry adapter are supplied separately in
the kit asset. No Modo application, SDK headers, CUDA toolkit, or NVIDIA driver is distributed.

The runtime ZIP retains CUDA/OptiX notices and includes collected upstream and
MSYS2 dependency license files under `runtime/licenses`. Dependency package
metadata and source locations are recorded under `runtime/provenance`; native
port source pins are also in `patches/native-windows/sources.json` in this repo.
Third-party components retain their own licenses; the plugin's Apache 2.0 license does
not relicense them. Bundled example assets retain their accompanying notices.

Bundled library examples: unmodified OpenMoonRay/openmoonray testdata, Apache-2.0. See `assets/library/examples/LICENSE.txt`
and `SOURCE.txt`. MoonRay's example scenes, in the separate content ZIP, each keep their own license in their folder's
`LICENSE.txt`; they are not part of the kit ZIP.

Release checksums identify the packaged files. They do not certify production
readiness or compatibility with a clean Windows installation.

## Runtime libraries

The runtime ZIP's programs (MoonRay's AVX and AVX2 builds, XPU2, MoonLightIPR and the kit's helper programs) load
the open-source libraries below. They are MSYS2 UCRT64 packages (https://packages.msys2.org), installed unchanged:
this project did not write or modify them. Each keeps its own license, which this project's Apache License 2.0 does
not change. Their license texts ship in `runtime/licenses/msys2-ucrt64/`, and each package's record (version, upstream,
license) in `runtime/provenance/msys2/`. MSYS2 publishes the source of every version listed at
https://repo.msys2.org/mingw/sources/ as `mingw-w64-<library>-<version>.src.tar.zst`, with its build recipe at
https://github.com/msys2/MINGW-packages.

Some are under the GNU LGPL, and these under the GNU GPL: ffmpeg (the GPL 3.0 or later as MSYS2 builds it; OpenImageIO, which MoonRay and XPU2 use to read and write images, loads it to read movie files); x264 (GPL 2.0 or later; FFmpeg and libheif load it); x265 (GPL 2.0 or later; FFmpeg and libheif load it); xvidcore (GPL 2.0 or later; FFmpeg loads it); vid.stab (GPL 2.0 or later; FFmpeg loads it); zvbi (GPL 2.0 or later in part; FFmpeg loads it); openal (GPL 2.0 or later as MSYS2 records it; FFmpeg loads it); jbigkit (GPL 2.0; libtiff loads it).

MoonRay's AVX2 build uses the AVX build's copies of these libraries: the runtime ZIP holds each file once, and the
kit copies them beside the AVX2 renderer the first time it uses it (`runtime/avx2/modo-avx2-shared.json` lists them).

This list is made from the packaged files by `tools/third_party_runtime.py`; the release packager refuses a runtime
that ships a library missing from it.

| Library | Version | License | Upstream | Files |
| --- | --- | --- | --- | --- |
| angleproject | 2.1.r25748.890b5d8f-6 | BSD-3-Clause | http://angleproject.org/ | libEGL.dll, libGLESv2.dll |
| aom | 3.15.1-1 | BSD-2-Clause | https://aomedia.org/ | libaom.dll |
| blosc | 1.21.6-3 | BSD-3-Clause | https://blosc.org/ | libblosc.dll |
| brotli | 1.2.0-1 | MIT | https://github.com/google/brotli | libbrotlicommon.dll, libbrotlidec.dll, libbrotlienc.dll |
| bzip2 | 1.0.8-4 | custom | https://sourceware.org/bzip2/ | libbz2-1.dll |
| cairo | 1.18.6-2 | LGPL-2.1-or-later OR MPL-1.1 | https://cairographics.org/ | libcairo-2.dll, libcairo-gobject-2.dll |
| cppunit | 1.15.1-3 | LGPL-2.1-or-later | https://www.freedesktop.org/wiki/Software/cppunit | libcppunit-1-15-1.dll |
| crypto++ | 8.9.0-2 | BSL-1.0 | https://github.com/weidai11/cryptopp | libcryptopp.dll |
| dav1d | 1.5.4-1 | BSD-2-Clause | https://code.videolan.org/videolan/dav1d | libdav1d-7.dll |
| dcmtk | 3.7.0-4 | BSD-3-Clause | http://dicom.offis.de/dcmtk | libdcmdata.dll, libdcmimage.dll, libdcmimgle.dll, liboficonv.dll, liboflog.dll, libofstd.dll |
| dlfcn | 1.4.2-1 | MIT | https://github.com/dlfcn-win32/dlfcn-win32 | libdl.dll |
| embree | 4.4.1-3 | Apache-2.0 | https://www.embree.org/ | libembree4.dll |
| expat | 2.8.5-1 | MIT | https://libexpat.github.io/ | libexpat-1.dll |
| ffmpeg | 9.0.2-1 | GPL-3.0-or-later | https://ffmpeg.org/ | avcodec-63.dll, avdevice-63.dll, avfilter-12.dll, avformat-63.dll, avutil-61.dll, swresample-7.dll, swscale-10.dll |
| fmt | 12.2.0-1 | MIT | https://fmt.dev | libfmt-12.dll |
| fontconfig | 2.18.3-1 | custom | https://wiki.freedesktop.org/www/Software/fontconfig/ | libfontconfig-1.dll |
| freetype | 2.14.3-1 | GPL-2.0-or-later OR FTL | https://www.freetype.org/ | libfreetype-6.dll |
| fribidi | 1.0.17-1 | LGPL-2.1-or-later | https://github.com/fribidi/fribidi | libfribidi-0.dll |
| gcc | 16.2.0-4 | GPL-3.0-or-later WITH GCC-exception-3.1 AND GFDL-1.3-or-later | https://gcc.gnu.org | libatomic-1.dll, libgcc_s_seh-1.dll, libgomp-1.dll, libstdc++-6.dll |
| gdk-pixbuf2 | 2.44.7-1 | LGPL-2.1-or-later | https://gitlab.gnome.org/GNOME/gdk-pixbuf | libgdk_pixbuf-2.0-0.dll |
| gettext | 1.0-1 | GPL-3.0-or-later AND LGPL-2.1-or-later | https://www.gnu.org/software/gettext/ | libintl-8.dll |
| ggml | 0.25.3-1 | MIT | https://github.com/ggml-org/ggml | ggml-0.dll, ggml-base-0.dll |
| giflib | 6.1.3-1 | MIT | https://sourceforge.net/projects/giflib/ | libgif-7.dll |
| glib2 | 2.90.0-1 | LGPL-2.1-or-later | https://gitlab.gnome.org/GNOME/glib | libgio-2.0-0.dll, libglib-2.0-0.dll, libgmodule-2.0-0.dll, libgobject-2.0-0.dll |
| gmp | 6.3.0-2 | LGPL3 GPL | https://gmplib.org/ | libgmp-10.dll |
| gnutls | 3.8.13-3 | GPL-3.0-or-later LGPL-2.1-or-later | https://www.gnutls.org/ | libgnutls-30.dll |
| graphite2 | 1.3.15-1 | LGPL-2.1-or-later | https://github.com/silnrsi/graphite | libgraphite2.dll |
| gsm | 1.0.24-1 | custom | https://www.quut.com/gsm/ | libgsm.dll |
| gst-plugins-base | 1.28.7-1 | LGPL-2.1-or-later | https://gstreamer.freedesktop.org/ | libgstapp-1.0-0.dll, libgstaudio-1.0-0.dll, libgstpbutils-1.0-0.dll, libgstriff-1.0-0.dll, libgsttag-1.0-0.dll, libgstvideo-1.0-0.dll |
| gstreamer | 1.28.7-1 | LGPL-2.1-or-later | https://gstreamer.freedesktop.org/ | libgstbase-1.0-0.dll, libgstreamer-1.0-0.dll |
| harfbuzz | 14.5.0-1 | MIT | https://harfbuzz.github.io/ | libharfbuzz-0.dll |
| highway | 1.4.0-3 | Apache-2.0 | https://github.com/google/highway | libhwy.dll |
| imath | 3.2.3-3 | BSD-3-Clause | https://www.openexr.com/ | libImath-3_2.dll |
| jbigkit | 2.1-6 | GPL-2.0 | https://www.cl.cam.ac.uk/~mgk25/jbigkit/ | libjbig-0.dll |
| kvazaar | 2.3.2-1 | BSD-3-Clause | https://ultravideo.fi/kvazaar.html | libkvazaar-7.dll |
| lame | 3.100-3 | LGPL | https://lame.sourceforge.io/ | libmp3lame-0.dll |
| lcms2 | 2.19.1-1 | MIT AND GPL-3.0-or-later | https://www.littlecms.com/color-engine/ | liblcms2-2.dll |
| lerc | 4.1.1-1 | Apache-2.0 | https://github.com/Esri/lerc | libLerc.dll |
| libass | 0.17.5-1 | ISC | https://github.com/libass/libass | libass-9.dll |
| libavif | 1.4.2-1 | BSD-2-Clause | https://github.com/AOMediaCodec/libavif | libavif-16.dll |
| libbluray | 1.5.0-1 | LGPL-2.1-or-later | https://www.videolan.org/developers/libbluray.html | libbluray-4.dll |
| libcaca | 0.99.beta20-8 | LGPL | https://github.com/cacalabs/libcaca | libcaca-0.dll |
| libdatrie | 0.2.14-1 | LGPL | https://linux.thai.net/projects/datrie | libdatrie-1.dll |
| libde265 | 1.1.3-1 | LGPL-3.0-or-later MIT | https://github.com/strukturag/libde265 | libde265-0.dll |
| libdeflate | 1.26-1 | MIT | https://github.com/ebiggers/libdeflate | libdeflate.dll |
| libdovi | 3.4.0-1 | MIT | https://github.com/quietvoid/dovi_tool/tree/main/dolby_vision | libdovi.dll |
| libffi | 3.8.0-1 | MIT | https://sourceware.org/libffi | libffi-8.dll |
| libgme | 0.6.5-2 | LGPL | https://github.com/libgme/game-music-emu | libgme.dll |
| libheif | 1.23.5-1 | LGPL-3.0 AND MIT | https://github.com/strukturag/libheif | libheif.dll |
| libiconv | 1.19-1 | LGPL-2.1-or-later documentation:GPL-3.0-or-later | https://www.gnu.org/software/libiconv/ | libiconv-2.dll |
| libidn2 | 2.3.8-4 | GPL-2.0-or-later LGPL-3.0-or-later | https://www.gnu.org/software/libidn/#libidn2 | libidn2-0.dll |
| libjpeg-turbo | 3.2.0-1 | custom:BSD-like | https://libjpeg-turbo.virtualgl.org/ | libjpeg-8.dll |
| libjxl | 0.12.0-1 | BSD-3-Clause | https://jpeg.org/jpegxl/ | libjxl.dll, libjxl_cms.dll, libjxl_threads.dll |
| liblc3 | 1.1.3-1 | Apache-2.0 | https://github.com/google/liblc3 | liblc3-1.dll |
| libmodplug | 0.8.9.0-5 | PublicDomain | https://modplug-xmms.sourceforge.io/ | libmodplug-1.dll |
| libogg | 1.3.6-1 | BSD-3-Clause | https://xiph.org/ | libogg-0.dll |
| libplacebo | 7.360.1-2 | LGPL2.1 | https://code.videolan.org/videolan/libplacebo | libplacebo-360.dll |
| libpng | 1.6.58-1 | custom | http://www.libpng.org/pub/png/libpng.html | libpng16-16.dll |
| libraw | 0.22.2-2 | LGPL-2.1 OR CDDL-1.0 | https://www.libraw.org/ | libraw-25.dll |
| librsvg | 2.63.2-1 | LGPL-2.1-or-later | https://wiki.gnome.org/Projects/LibRsvg | librsvg-2-2.dll |
| libsoxr | 0.1.3-5 | LGPL | https://sourceforge.net/p/soxr/wiki/Home/ | libsoxr.dll |
| libssh | 0.12.2-1 | LGPL-2.1-or-later | https://www.libssh.org/ | libssh.dll |
| libtasn1 | 4.21.0-1 | GPL3, LGPL | https://www.gnu.org/software/libtasn1/ | libtasn1-6.dll |
| libthai | 0.1.30-1 | LGPL-2.1-or-later | https://linux.thai.net/projects/libthai | libthai-0.dll |
| libtheora | 1.2.0-1 | BSD-3-Clause | https://www.theora.org | libtheoradec-2.dll, libtheoraenc-2.dll |
| libtiff | 4.7.2-1 | MIT | https://libtiff.gitlab.io/libtiff/ | libtiff-6.dll |
| libultrahdr | 1.5.1-1 | Apache-2.0 AND MIT | https://github.com/google/libultrahdr | libuhdr-1.dll |
| libunibreak | 7.0-1 | Zlib | https://github.com/adah1972/libunibreak/ | libunibreak-7.dll |
| libunistring | 1.4.2-1 | LGPL-3.0-or-later OR GPL-3.0-or-later | https://www.gnu.org/software/libunistring | libunistring-5.dll |
| libva | 2.24.1-1 | MIT | https://intel.github.io/libva/ | libva.dll, libva_win32.dll |
| libvorbis | 1.3.7-3 | custom | https://xiph.org/ | libvorbis-0.dll, libvorbisenc-2.dll |
| libvpl | 2.17.0-1 | MIT | https://intel.github.io/libvpl | libvpl-2.dll |
| libvpx | 1.17.0-1 | BSD-3-Clause | https://www.webmproject.org/ | libvpx-1.dll |
| libwebp | 1.6.0-1 | BSD-3-Clause | https://developers.google.com/speed/webp/ | libsharpyuv-0.dll, libwebp-7.dll, libwebpdemux-2.dll, libwebpmux-3.dll |
| libxml2 | 2.15.4-1 | MIT | https://gitlab.gnome.org/GNOME/libxml2/-/wikis/home | libxml2-16.dll |
| libyuv | 1924.r2921.644251f25-2 | BSD-3-Clause | https://chromium.googlesource.com/libyuv/libyuv | libyuv.dll |
| lua | 5.5.1-1 | MIT | https://www.lua.org/ | lua55.dll |
| lz4 | 1.10.0-1 | BSD GPL2 | https://lz4.github.io/lz4/ | liblz4.dll |
| minizip-ng | 4.2.0-1 | Zlib | https://github.com/zlib-ng/minizip-ng/ | libminizip-ng-1.dll |
| nettle | 4.0-1 | GPL-2.0-or-later LGPL-3.0-or-later | https://www.lysator.liu.se/~nisse/nettle | libhogweed-7.dll, libnettle-9.dll |
| openal | 1.25.2-1 | GPL-2.0-or-later | https://github.com/kcat/openal-soft | libopenal-1.dll |
| opencolorio | 2.5.2-1 | BSD-3-Clause | https://opencolorio.org/ | libOpenColorIO_2_5.dll |
| opencore-amr | 0.1.6-1 | Apache | https://opencore-amr.sourceforge.io/ | libopencore-amrnb-0.dll, libopencore-amrwb-0.dll |
| opencv | 5.0.0-5 | Apache-2.0 | https://opencv.org/ | libopencv_core-500.dll, libopencv_flann-500.dll, libopencv_geometry-500.dll, libopencv_imgcodecs-500.dll, libopencv_imgproc-500.dll, libopencv_videoio-500.dll |
| openexr | 3.4.15-2 | BSD-3-Clause | https://www.openexr.com/ | libIex-3_4.dll, libIlmThread-3_4.dll, libOpenEXR-3_4.dll, libOpenEXRCore-3_4.dll |
| openh264 | 2.6.0-2 | BSD-2-Clause | https://www.openh264.org/ | libopenh264-7.dll |
| openimagedenoise | 2.3.3-5 | Apache-2.0 | https://openimagedenoise.github.io/ | libOpenImageDenoise-2.dll, libOpenImageDenoise_core.dll, libOpenImageDenoise_device_cpu.dll |
| openimageio | 3.1.17.0-3 | Apache-2.0 | https://www.openimageio.org/ | libOpenImageIO-3.1.dll, libOpenImageIO_Util-3.1.dll, maketx.exe, oiiotool.exe |
| openjpeg2 | 2.5.4-2 | BSD-2-Clause | https://www.openjpeg.org/ | libopenjp2-7.dll |
| openjph | 0.32.0-1 | BSD-2-Clause | https://openjph.org/ | libopenjph-0.32.dll |
| openssl | 3.6.4-1 | Apache-2.0 | https://openssl-library.org | libcrypto-3-x64.dll |
| opensubdiv | 3.7.0-1 | custom:TOST-1.0 | http://graphics.pixar.com/opensubdiv | libosdCPU.dll |
| openvdb | 13.0.0-1 | MPL-2.0 | https://www.openvdb.org/ | libopenvdb-13.0.dll |
| opus | 1.6.1-1 | BSD-3-Clause | https://www.opus-codec.org/ | libopus-0.dll |
| orc | 0.4.44-1 | custom | https://gstreamer.freedesktop.org/projects/orc.html | liborc-0.4-0.dll |
| p11-kit | 0.26.5-1 | BSD-3-Clause | https://p11-glue.freedesktop.org/p11-kit.html | libp11-kit-0.dll |
| pango | 1.58.2-1 | LGPL-2.1 | https://www.pango.org/ | libpango-1.0-0.dll, libpangocairo-1.0-0.dll, libpangoft2-1.0-0.dll, libpangowin32-1.0-0.dll |
| pcre2 | 10.48-3 | BSD-3-Clause | https://pcre.org/ | libpcre2-8-0.dll |
| pixman | 0.46.4-3 | MIT | https://gitlab.freedesktop.org/pixman/pixman | libpixman-1-0.dll |
| ptex | 2.5.1-1 | BSD-3-Clause | https://ptex.us/ | libPtex.dll |
| pugixml | 1.16-1 | MIT | https://pugixml.org/ | libpugixml.dll |
| rav1e | 0.8.1-1 | BSD-2-Clause | https://github.com/xiph/rav1e/ | librav1e.dll |
| rtmpdump | 2.6-2 | GPL-2.0-or-later LGPL-2.1-or-later | https://rtmpdump.mplayerhq.hu/ | librtmp-1.dll |
| shaderc | 2026.3-1 | Apache-2.0 | https://github.com/google/shaderc | libshaderc_shared.dll |
| snappy | 1.2.2-2 | BSD-3-Clause | https://github.com/google/snappy | libsnappy.dll |
| speex | 1.2.1-1 | BSD | https://speex.org/ | libspeex-1.dll |
| spirv-cross | 1~1.4.357.0-1 | Apache-2.0 | https://github.com/KhronosGroup/SPIRV-Cross/ | libspirv-cross-c-shared.dll |
| srt | 1.5.7-1 | MPL-2.0 | https://www.srtalliance.org/ | libsrt.dll |
| svt-av1 | 4.2.0-1 | BSD-3-Clause-Clear | https://gitlab.com/AOMediaCodec/SVT-AV1 | libSvtAv1Enc-4.dll |
| tbb | 2023.1.0-1 | Apache-2.0 | https://software.intel.com/en-us/oneapi/onetbb | libtbb12.dll |
| vid.stab | 1.1.2-1 | GPL-2.0-or-later | http://public.hronopik.de/vid.stab | libvidstab.dll |
| vulkan-loader | 1~1.4.357.0-1 | Apache-2.0 | https://www.khronos.org/vulkan/ | vulkan-1.dll |
| whisper.cpp | 1~1.9.4.r181.gd09f61a70-1 | MIT | https://github.com/ggml-org/whisper.cpp | libwhisper-1.dll |
| winpthreads | 14.0.0.r426.g4564ee4b5-1 | MIT AND BSD-3-Clause-Clear | https://www.mingw-w64.org/ | libwinpthread-1.dll |
| x264 | 0.165.r3222.b35605a-3 | custom | https://www.videolan.org/developers/x264.html | libx264-165.dll |
| x265 | 4.3-1 | GPL | https://www.x265.org | libx265-217.dll |
| xvidcore | 1.3.7-5 | GPL | https://www.xvid.com/ | xvidcore.dll |
| xz | 5.8.4-1 | 0BSD AND LGPL-2.1-or-later AND GPL-2.0-or-later | https://tukaani.org/xz | liblzma-5.dll |
| yaml-cpp | 0.9.0-1 | MIT | https://github.com/jbeder/yaml-cpp | libyaml-cpp.dll |
| zimg | 3.0.6-3 | WTFPL | https://github.com/sekrit-twc/zimg | libzimg-2.dll |
| zlib | 1.3.2-2 | Zlib | https://www.zlib.net/ | zlib1.dll |
| zstd | 1.5.7-2 | BSD-3-Clause OR GPL-2.0-or-later | https://facebook.github.io/zstd/ | libzstd.dll |
| zvbi | 0.2.45-1 | GPL-2.0-or-later AND BSD-2-Clause AND LGPL-2.1-or-later AND MIT | http://zapping.sourceforge.net/cgi-bin/view/ZVBI/WebHome | libzvbi-0.dll |

## MoonLightIPR

MoonLightIPR, the GPU preview engine, is not third-party software: it was created by Raphael Tobar and is
released under this project's Apache License 2.0. It is not a DreamWorks Animation product and is not affiliated
with or endorsed by DreamWorks Animation. It runs on NVIDIA OptiX and CUDA, whose notices are above.

MoonLightIPR's velvet lobe reads two tables taken unchanged from OpenMoonRay (`moonlightipr/src/device/velvet_tables.h`),
Copyright 2023-2024 DreamWorks Animation LLC, under the Apache License 2.0; they keep that notice. See `moonlightipr/NOTICE.md`.

## OpenQMC

MoonLightIPR's kernel draws its samples from OpenQMC (https://github.com/AcademySoftwareFoundation/openqmc), an
Academy Software Foundation project, version 0.7.1: the headers of its Owen-scrambled Sobol sampler are kept
unchanged in `moonlightipr/third_party/openqmc` and compiled into `MoonLightIPRKernel.ptx`. Copyright Contributors
to the OpenQMC Project, under the Apache License 2.0, with NVIDIA's covenant not to assert patents; both texts ship in
the kit as `licenses/OpenQMC-LICENSE.txt` and `licenses/OpenQMC-LICENSE-NVIDIA.txt`, and beside MoonLightIPR in
`runtime/moonlightipr/licenses/`. Thanks to Framestore and the OpenQMC contributors for it.

## XPU2 and XPU2 Rhea

XPU2, the asynchronous Monte Carlo path tracer, and XPU2 Rhea, its surface radiance cache projector, are not
third-party software: they were designed by Raphael Tobar and are released under this project's Apache License 2.0. They are
not DreamWorks Animation products and are not affiliated with or endorsed by DreamWorks Animation. XPU2 implements
MoonRay's shading and runs on NVIDIA OptiX and CUDA, whose notices are above. Its own notices, for the MoonRay code it
adapts and the libraries it compiles in, are in `runtime-xpu2/THIRD_PARTY_NOTICES.md`.

The research tools in this repository's `rhea` folder, which are not part of the plugin, include a triangulation that
follows Delaunator (https://github.com/mapbox/delaunator, ISC License); its notice is kept beside it in
`rhea/DELAUNATOR_LICENSE.txt`. Rhea in XPU2 uses none of it.

## Rhizome

Rhizome, the decentralized rendering that spreads XPU2's frames across a studio's machines (MoonRay > Rhizome: Render
Across Machines, and `moonray_xpu2 rhizome`), is not third-party software: it was designed by Raphael Tobar and is
released under this project's Apache License 2.0. It is not a DreamWorks Animation product and is not affiliated with or
endorsed by DreamWorks Animation. It renders with XPU2 and MoonRay, whose notices are above. Its encryption (ECDH P-256
key exchange, AES-256-GCM) and its network discovery use Windows' own Cryptography API: Next Generation and network
libraries, which are part of Windows and are not shipped with the kit; it bundles no other third-party code.

## ISPC Texture Compressor

XPU2's texture overflow mode, and MoonLightIPR's textures, are compressed with Intel's ISPC Texture Compressor (https://github.com/GameTechDev/ISPCTextureCompressor,
commit 79ddbc9; `upstream/ISPCTextureCompressor`, which Git ignores). `ispc_texcomp.cpp` and `kernel.ispc` are compiled unchanged into
`moonray_xpu2.exe` and `moonlightipr_session.exe`, and `xpu2/interactive/bc6h_core.h` is generated from the format's layouts in `kernel.ispc`.

Copyright 2017 Intel Corporation. MIT License: permission is hereby granted, free of charge, to any person obtaining a copy of this
software and associated documentation files, to deal in the Software without restriction, including without limitation the rights to use,
copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, subject to the copyright notice and this
permission notice being included in all copies or substantial portions of the Software. THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY
OF ANY KIND. The whole text is in the kit, in `licenses/ISPCTextureCompressor-LICENSE.txt`.

## meshoptimizer

The realtime previews' mesh simplification uses meshoptimizer by Arseny Kapoulkine (zeux), version 0.22, under the MIT
License: https://github.com/zeux/meshoptimizer. Its simplifier, index generator and allocator (`allocator.cpp`,
`indexgenerator.cpp`, `simplifier.cpp`, with `meshoptimizer.h`) are compiled unchanged into the geometry adapter,
`bin/MoonRayGeometry.lx`, which `native-modo/simplify.cpp` (`MR_simplify`) calls, and into XPU2's preview session for its coarse first pass
(`xpu2/interactive/xpu2_meshopt.cc`, called by `coarse_geometry.h`). Its sources are not committed here
(`upstream/meshoptimizer`, from the v0.22 release, is ignored by Git). Its copyright and license notice ship with the kit
in `licenses/meshoptimizer-LICENSE.md`: Copyright (c) 2016-2024 Arseny Kapoulkine. Thanks to zeux for it.

## Ocean: Jerry Tessendorf's "Simulating Ocean Water"

The MoonShine graph's Ocean and Ocean Foam nodes are based on Jerry Tessendorf's research paper "Simulating Ocean
Water" (SIGGRAPH course notes, 2001, revised 2004): a Phillips spectrum of waves driven by the wind, summed by FFT into a
tile that repeats seamlessly, the crests made choppy by a sideways push, and the foam from where that push folds the
surface over (its Jacobian). The kit's implementation (`moonray_modo/ocean.py`, and `native-port/modo_ocean.cpp`,
shipped as `bin/modo_ocean.dll`) was written for this project from the paper and is under this project's Apache License 2.0;
it includes no code from the paper or from elsewhere. Credit and thanks to Jerry Tessendorf for the paper.

The cascades, the swell and the crest glow (the Ocean Crest node) are this project's own extensions, not part of the
paper. The crest glow was inspired by Alexander Alekseev's "Seascape" shader (2014,
https://www.shadertoy.com/view/Ms2SD1, CC BY-NC-SA 3.0), which brightens the water where the waves stand high; the kit
shares none of that shader's code. Credit and thanks to Alexander Alekseev for the idea.
