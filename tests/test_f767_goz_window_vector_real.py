from pathlib import Path
import tempfile
import unittest

from compat.fixes import prepare_fixed_sources
from compat.frontend import CompatibilityError, tokenize, translate
from compat.goz_window_vector_real import FIX, TARGET, lower, source_for_target
from compat.project import read_source


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Libs/uLibProc.mpas'
DECLARATION = 'Procedure CosSinBetween2Vectors(Lx,Ly,Sx,Sy:Double; var CosFi,SinFi : Double);'


def significant(source):
    return [token for token in tokenize(source) if token.kind not in ('comment','space')]


@unittest.skipUnless(SOURCE.is_file(),'GOZ-Window snapshot is not installed')
class GozWindowVectorRealTests(unittest.TestCase):
    def setUp(self):
        self.source = read_source(SOURCE)[0]
        _, _, self.applied = prepare_fixed_sources([SOURCE],[self.source],(FIX,))
        start = self.source.index(DECLARATION,self.source.index('implementation'))
        stop = self.source.index('Function ArcTan2',start)
        self.probe = 'unit uLibProc;\n'+DECLARATION+'\nimplementation\n'+self.source[start:stop]+'end.'

    def test_exact_module_target_and_four_type_tokens(self):
        self.assertEqual(source_for_target(self.applied,TARGET,'VFPV3_D16'),str(SOURCE))
        self.assertIsNone(source_for_target([],TARGET,'SOFT'))
        _,types = lower(significant(self.source),True)
        self.assertEqual(len(types),4)
        with self.assertRaisesRegex(CompatibilityError,'MP007'):
            translate(self.probe,target=TARGET)
        generated,_ = translate(self.probe,target=TARGET,goz_window_vector_real=True)
        self.assertEqual(generated.count('Lx,Ly,Sx,Sy:Real; var CosFi,SinFi : Real'),2)
        self.assertEqual(generated.count('APCGozWindowReal.VectorCosSin'),1)

    def test_other_types_and_changed_body_remain_diagnostic(self):
        changed = self.probe.replace('unit uLibProc;','unit uLibProc; var Unrelated:Double;')
        with self.assertRaisesRegex(CompatibilityError,'MP007'):
            translate(changed,target=TARGET,goz_window_vector_real=True)
        changed = self.probe.replace('CosFi := 1;', 'CosFi := 0;',1)
        with self.assertRaisesRegex(ValueError,'FIX001.*assignment order'):
            lower(significant(changed),True)
        changed = self.probe.replace(': Double);',': Real);',1)
        with self.assertRaisesRegex(ValueError,'FIX001.*VAR Double'):
            lower(significant(changed),True)

    def test_different_sha_or_fpu_mode_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'FIX001.*requires STM32F767ZI'):
            source_for_target(self.applied,'STM32H743VI','VFPV3_D16')
        with self.assertRaisesRegex(ValueError,'FIX001.*requires the hardware FPU'):
            source_for_target(self.applied,TARGET,'SOFT')
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)/SOURCE.name
            path.write_bytes(SOURCE.read_bytes()+b' ')
            with self.assertRaisesRegex(ValueError,'FIX001.*unchanged uLibProc'):
                prepare_fixed_sources([path],[read_source(path)[0]],(FIX,))
