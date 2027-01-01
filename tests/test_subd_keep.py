# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A pose moves a subdivision surface's points and none of its connections: XPU2 keeps what MoonRay makes of those for the next
tessellation (xpu2/interactive/subd_keep.h). The function that uses it is MoonRay's own tessellate, taken out of its source as the
library is built, with the statements that make the kept tables replaced. Here: that it is taken whole, that a MoonRay whose
statements read otherwise stops the build instead of giving another surface, and who may keep nets. That the surfaces are the same
bit for bit is xpu2/interactive/check_subd_keep.py's to say, with the library built."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'xpu2/interactive'
sys.path.insert(0, str(SOURCE))
import build_geom  # noqa: E402

MOONRAY = ROOT / build_geom.SUBDIVISION
# The statements of MoonRay's tessellate that make a net's tables, or let them go.
STATEMENTS = ('    bool noTessellation = mMeshResolution <= 1;\n', ' tessellationFactors = computeSubdTessellationFactor(', '    SubdTopologyIdLookup topologyIdLookup(',
              '    std::vector<SubdQuadTopology> quadTopologies = generateSubdQuadTopology(', '        SubdTopologyIdLookup fvarTopologyIdLookup(',
              '        std::vector<SubdQuadTopology> fvarQuadTopologies = generateSubdQuadTopology(',
              '    OpenSubdiv::Far::TopologyRefiner* refiner = createTopologyRefiner(', '        refiner->RefineUniform(', '        refiner->RefineAdaptive(',
              '    const OpenSubdiv::Far::PatchTable* patchTable = OpenSubdiv::Far::PatchTableFactory::Create(',
              '    std::vector<DisplacementFootprint> displacementFootprints;\n', '    delete refiner;\n    delete patchTable;\n')


class DefinitionTest(unittest.TestCase):
    def test_it_ends_at_its_own_brace(self):
        text = '''
void
one(int a)
{
    // a comment's } is none
    /* nor is this } one */
    const char* said = "a string's } and \\"}\\"";
    char c = '}', d = '\\'';
    if (a) { two(); }
}

struct Two {
    int x;
};
int after = 1;
'''
        one = build_geom.definition(text, 'void\none(')
        self.assertTrue(one.startswith('void\none(int a)') and one.endswith('    if (a) { two(); }\n}'), one)
        self.assertEqual(build_geom.definition(text, 'struct Two'), 'struct Two {\n    int x;\n};')

    def test_none_and_two_are_refused(self):
        for text in ('\nint x;\n', '\nstruct A {};\nstruct A {};\n', '\nstruct A {\n'):
            with self.subTest(text), self.assertRaises(RuntimeError):
                build_geom.definition(text, 'struct A')


@unittest.skipUnless(MOONRAY.is_file(), "needs MoonRay's source")
class KeptSourceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = MOONRAY.read_text(encoding='utf-8').replace('\r\n', '\n')
        cls.made = build_geom.kept_source(cls.text)
        cls.own = build_geom.definition(cls.text, 'void\nOpenSubdivMesh::tessellate(')
        cls.kept = cls.made[cls.made.index('KeptMesh::tessellateKept('):]

    def test_it_says_whose_it_is(self):
        self.assertIn('Copyright 2023-2024 DreamWorks Animation LLC', self.made)
        self.assertIn('SPDX-License-Identifier: Apache-2.0', self.made)

    def test_the_tables_are_the_kept_ones(self):
        for made in STATEMENTS:
            with self.subTest(made.strip()):
                self.assertIn(made, self.own)
        for gone in ('delete refiner', 'delete patchTable', '= computeSubdTessellationFactor(', '= generateSubdQuadTopology(', 'OpenSubdivMesh::tessellate('):
            with self.subTest(gone):
                self.assertNotIn(gone, self.kept)
        self.assertEqual(self.kept.count('if (!refined)'), 3)
        self.assertEqual(self.kept.count('refined ? kept.'), 2)

    def test_all_the_rest_is_moonrays(self):
        """Of its lines only those that make the tables differ."""
        import difflib
        gone = [line[2:].strip() for line in difflib.ndiff(self.own.splitlines(), ('void\n' + self.kept).splitlines()) if line.startswith('- ')]
        starts = tuple(s.strip().split('\n')[0] for s in STATEMENTS)
        for line in gone:
            with self.subTest(line):
                self.assertTrue(any(s in line for s in starts) or line == 'delete patchTable;' or line.startswith('OpenSubdivMesh::tessellate('), line)

    def test_the_arithmetic_is_the_librarys(self):
        """The functions on points are declared alone, for the runtime's MoonRay library to answer: no second copy of them here."""
        for name in ('generatePatchCvs', 'evalLimitSurface', 'generatePrimVarCvs', 'evalLimitAttributes'):
            with self.subTest(name):
                at = self.made.index('void\n' + name + '(')
                self.assertEqual(self.made[at:].split(';', 1)[0].count('{'), 0)
                self.assertEqual(self.made.count('void\n' + name + '('), 1)

    def test_a_statement_that_reads_otherwise_stops_the_build(self):
        for statement in STATEMENTS:
            for changed in (self.text.replace(statement, statement.replace('(', ' (', 1).replace(';', ' ;', 1)), self.text.replace(statement, statement * 2)):
                with self.subTest(statement.strip()):
                    self.assertNotEqual(changed, self.text)
                    with self.assertRaisesRegex(RuntimeError, 'tessellate has not one'):
                        build_geom.kept_source(changed)

    def test_line_ends_make_no_difference(self):
        self.assertEqual(build_geom.kept_source(self.text.replace('\n', '\r\n')), self.made)


class LibraryTest(unittest.TestCase):
    def test_only_the_librarys_own_thread_keeps_nets(self):
        text = (SOURCE / 'xpu2_geom.cc').read_text(encoding='utf-8')
        self.assertIn('return std::string(!geometryThread() ? "0" : v ? v : "1");', text)
        self.assertIn('getenv("XPU2_SESSION_SUBD_KEEP")', text)
        self.assertEqual(text.count('keptNets()'), 3)       # (made once, asked by a tessellation and by one's recipe)
        recipe = text[text.index('int x2SubdRecipe('):]
        self.assertLess(recipe.index('return onGeometryThread('), recipe.index('keptNets()'))

    def test_the_library_is_made_again_with_what_it_is_made_of(self):
        text = (SOURCE / 'build_session.py').read_text(encoding='utf-8')
        key = text[text.index('key = sha_text('):text.index("cached = out.parent / 'geom-cache' / key")]
        for part in ("'subd_keep.h'", "'subd_recipe.h'", "'xpu2_geom.cc'", "'build_geom.py'", 'sha(source / SUBDIVISION)'):
            with self.subTest(part):
                self.assertIn(part, key)
        self.assertIn('files.append(source / SUBDIVISION)', text)


if __name__ == '__main__':
    unittest.main()
