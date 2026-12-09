"""Check the GOZ-G2T-specific primitive record proof against the pinned units."""

from pathlib import Path
import unittest

from compat import goz_g2t_primitive_with as proof
from compat.project import read_source
from compat.string_project import StringProject


ROOT = Path(__file__).resolve().parents[1] / 'legacy-snapshots/autonomy-20261206/GOZ-G2T'
PATHS = [ROOT / name for name in ('uMainCycle.mpas', 'Navi/uTrack.mpas', 'Navi/uLighthouse.mpas', 'Libs/uLibProc.mpas', 'uTranslate.mpas')]


@unittest.skipUnless(all(path.is_file() for path in PATHS), 'GOZ-G2T snapshot missing')
class G2TPrimitiveWithTests(unittest.TestCase):
    def setUp(self):
        self.texts = [read_source(path)[0] for path in PATHS]
        self.plan = proof.plan(PATHS,self.texts)

    def test_exact_both_source_scopes(self):
        project = StringProject(self.texts,PATHS)
        scopes = proof.verify_project(project.modules,[self.plan],proof.TARGET)[str(PATHS[0])]
        cycle = project.modules[0]
        positions = [(cycle.tokens[start].line,cycle.tokens[scope.end].line) for start,scope in scopes.items()]
        self.assertEqual(positions,[(1362,1370),(1617,1625)])
        self.assertEqual([len(s.field_positions) for s in scopes.values()],[11,11])

    def test_rejects_changed_pin_or_wrong_target(self):
        with self.assertRaisesRegex(ValueError,'FIX001.*unchanged source'):
            proof.plan(PATHS,[self.texts[0]+' ',*self.texts[1:]])
        with self.assertRaisesRegex(ValueError,'FIX001.*unchanged sources'):
            proof.plan(PATHS[:-1],self.texts[:-1])
        with self.assertRaisesRegex(ValueError,'FIX001.*STM32F767ZI'):
            proof.verify_project(StringProject(self.texts,PATHS).modules,[self.plan],'STM32F401RC')

    def test_rejects_dynamic_index_or_swapped_writes(self):
        source = self.texts[0]
        for replaced in (source.replace('with arPr[0]', 'with arPr[1]', 1),
                         source.replace('x1 := FieldWindow.FieldWinTargetX;', 'x2 := FieldWindow.FieldWinTargetX;',1),
                         source.replace('kspeed := 0.2;', 'kspeed := 0.3;',1)):
            with self.subTest(replaced=replaced==source), self.assertRaisesRegex(ValueError,'FIX001.*measured'):
                proof.verified_scopes(StringProject([replaced],PATHS[:1]).modules[0])


if __name__ == '__main__':
    unittest.main()
