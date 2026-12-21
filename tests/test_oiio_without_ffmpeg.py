# SPDX-License-Identifier: Apache-2.0
"""OpenImageIO built without FFmpeg (tools/build_oiio.py) and put into the runtimes (tools/swap_oiio.py): the recipe
changes only its switches, the patches go in in the recipe's order, the symbol check reads objdump's tables, staging
takes the rebuilt files and refuses a runtime still holding FFmpeg, and the citation says so. The user, 2026-12-20: "do
the rebuild without FFmpeg"."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import build_oiio
import swap_oiio

RECIPE = '''pkgdesc="A library for reading and writing images, including classes, utilities, and applications (mingw-w64)"
depends=("${MINGW_PACKAGE_PREFIX}-dcmtk"
         "${MINGW_PACKAGE_PREFIX}-ffmpeg"
         "${MINGW_PACKAGE_PREFIX}-fmt"
         "${MINGW_PACKAGE_PREFIX}-opencv"
         "${MINGW_PACKAGE_PREFIX}-zlib")
prepare() {
  cd "${srcdir}"/OpenImageIO-${pkgver}
  apply_patch_with_msg \\
    0000-workaround-ansidecl-h-PTR-define-conflict.patch \\
    0002-mingw-putenv.patch \\

  # 08acb93ef17432e86cc6e9b82e0388b273ec9c46.patch
  apply_patch_with_msg \\
    0003-backport-compiled-fmt-option.patch

  # https://github.com/AcademySoftwareFoundation/OpenImageIO/issues/5124
  apply_patch_with_msg 5129.patch
}

build() {
    cmake \\
      -DCMAKE_CXX_STANDARD=17 \\
      -DUSE_FREETYPE=ON \\
      -DUSE_OPENCV=ON \\
      -DUSE_OPENGL=ON \\
      -DUSE_QT=ON \\
      -DUSE_FFMPEG=ON \\
      -S "OpenImageIO-${pkgver}"
}

package() {
  for _f in "${pkgdir}${MINGW_PREFIX}"/lib/cmake/OpenImageIO/*.cmake; do
    sed -e "s|${PREFIX_WIN}|\\$\\{_IMPORT_PREFIX\\}|g" -i ${_f}
    sed -e "s|${MINGW_PREFIX}|\\$\\{_IMPORT_PREFIX\\}|g" -i ${_f}
  done
}
'''

OBJDUMP = '''
The Import Tables (interpreted .idata section contents)
 vma:            Hint    Time      Forward  DLL       First
                 Table   Stamp     Chain    Name      Thunk
 0012c000       0012c3d4 00000000 00000000 0012e6a0 0012c9f4

\tDLL Name: libOpenImageIO-3.1.dll
\tvma:  Hint/Ord Member-Name Bound-To
\t12d0e8\t  612  _ZN4OIIO10ImageInput4openERKSs
\t12d10c\t  1001  _ZN4OIIO8ImageBufC1Ev

\tDLL Name: KERNEL32.dll
\tvma:  Hint/Ord Member-Name Bound-To
\t12d200\t  300  CreateFileW

There is an export table in .edata at 0x1234

[Ordinal/Name Pointer] Table -- Ordinal Base 1
\t[   0] _ZN4OIIO10ImageInput4openERKSs
\t[   1] _ZN4OIIO8ImageBufC1Ev
\t[   2] _ZN4OIIO8ImageBufD1Ev

The Function Table (interpreted .pdata section contents)
'''

# The same, as the toolchain's binutils writes it: an ordinal column, and exports under an Ordinal Hint Name heading.
OBJDUMP_NEW = '''
\tDLL Name: libOpenImageIO-3.1.dll
\tvma:     Ordinal  Hint  Member-Name  Bound-To
\t00030de0  <none>  016c  _ZN11OpenImageIO4v3_113TextureSystem10invalidateENS0_7ustringEb
\t00030de8  <none>  0171  _ZN11OpenImageIO4v3_113TextureSystem11reset_statsEv

\tDLL Name: KERNEL32.dll
\tvma:     Ordinal  Hint  Member-Name  Bound-To
\t00030f00  <none>  011b  CreateFileW

[Ordinal/Name Pointer] Table -- Ordinal Base 1
\t          Ordinal   Hint Name
\t[   0] +base[   1]  0000 _ZN11OpenImageIO4v3_113TextureSystem10invalidateENS0_7ustringEb
\t[   1] +base[   2]  0001 _ZN11OpenImageIO4v3_113TextureSystem11reset_statsEv

The Function Table (interpreted .pdata section contents)
'''


class RecipeTests(unittest.TestCase):
    def test_only_the_switches_change(self):
        text = build_oiio.recipe(RECIPE, Path('C:/deps/ucrt64'))
        for switch in ('-DUSE_OPENCV=OFF', '-DUSE_OPENGL=OFF', '-DUSE_QT=OFF', '-DUSE_FFMPEG=OFF', '-DUSE_PYTHON=OFF',
                       '"-DRobinmap_ROOT=C:/deps/ucrt64"', '-DGIT_EXECUTABLE=C:/no-downloads/git.exe',
                       '-DOIIO_DOWNLOAD_MISSING_TESTDATA=OFF', '--preprocessor=gcc.exe'):
            self.assertIn(switch, text)
        for gone in ('-DUSE_FFMPEG=ON', '-DUSE_OPENCV=ON', '-ffmpeg"', '-opencv"'):
            self.assertNotIn(gone, text)
        self.assertIn('-dcmtk"', text)
        self.assertIn('-DCMAKE_CXX_STANDARD=17', text)
        self.assertEqual(text.count('-i "${_f}"'), 2)
        # A recipe that changed is refused, not half edited.
        with self.assertRaises(ValueError):
            build_oiio.recipe(RECIPE.replace('-DUSE_FFMPEG=ON', ''), Path('C:/deps'))

    def test_the_patches_in_the_recipes_order(self):
        self.assertEqual(build_oiio.patches(RECIPE), ['0000-workaround-ansidecl-h-PTR-define-conflict.patch',
                                                      '0002-mingw-putenv.patch', '0003-backport-compiled-fmt-option.patch',
                                                      '5129.patch'])

    def test_nothing_is_fetched(self):
        source = (ROOT / 'tools/build_oiio.py').read_text(encoding='utf-8')
        self.assertIn("Downloading local|Building local|Cloning ", source)
        self.assertIn("'--homedir', '/etc/pacman.d/gnupg'", source)
        pins = json.loads((ROOT / 'patches/native-windows/oiio-sources.json').read_text(encoding='utf-8'))
        self.assertEqual(pins['openimageio']['recipe'], 'mingw-w64-openimageio 3.1.17.0-3')
        for key in ('openimageio', 'robin_map'):
            self.assertEqual(len(pins[key]['sha256']), 64)
            self.assertTrue(pins[key]['url'].startswith('https://repo.msys2.org/mingw/'))


class SwapTests(unittest.TestCase):
    def test_objdump_tables_are_read(self):
        imported = swap_oiio.imported(OBJDUMP)
        self.assertEqual(imported['libopenimageio-3.1.dll'], ['_ZN4OIIO10ImageInput4openERKSs', '_ZN4OIIO8ImageBufC1Ev'])
        self.assertEqual(imported['kernel32.dll'], ['CreateFileW'])
        self.assertEqual(swap_oiio.exported(OBJDUMP), {'_ZN4OIIO10ImageInput4openERKSs', '_ZN4OIIO8ImageBufC1Ev',
                                                        '_ZN4OIIO8ImageBufD1Ev'})

    def test_the_toolchains_objdump_tables_are_read(self):
        imported = swap_oiio.imported(OBJDUMP_NEW)
        self.assertEqual(imported['libopenimageio-3.1.dll'], ['_ZN11OpenImageIO4v3_113TextureSystem10invalidateENS0_7ustringEb',
                                                              '_ZN11OpenImageIO4v3_113TextureSystem11reset_statsEv'])
        self.assertEqual(imported['kernel32.dll'], ['CreateFileW'])
        self.assertEqual(swap_oiio.exported(OBJDUMP_NEW), set(imported['libopenimageio-3.1.dll']))

    def test_ffmpeg_is_what_may_not_load(self):
        for name in ('avcodec-63.dll', 'avformat-63.dll', 'swscale-10.dll', 'libopencv_videoio-500.dll'):
            self.assertTrue(swap_oiio.FORBIDDEN.match(name), name)
        for name in ('libheif.dll', 'libOpenImageIO-3.1.dll', 'libavif-16.dll'):
            self.assertFalse(swap_oiio.FORBIDDEN.match(name), name)


class StagingTests(unittest.TestCase):
    def test_staging_takes_the_rebuilt_openimageio(self):
        source = (ROOT / 'tools/stage_runtime.py').read_text(encoding='utf-8')
        self.assertIn("search = [build / 'bin', build / 'log4cplus/bin', oiio, tools]", source)
        self.assertIn("pending.append(oiio / 'maketx.exe')", source)
        self.assertIn("pending.append(oiio / 'oiiotool.exe')", source)
        self.assertIn('stage into a new folder', source)
        self.assertIn("'oiio-sources.json'", (ROOT / 'tools/package_development_release.py').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
