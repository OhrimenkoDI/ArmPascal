from pathlib import Path
import tempfile
import unittest

from compat.dwt_sfr_f767 import FIX, TARGET, verify_project
from compat.fixes import prepare_fixed_sources
from compat.frontend import CompatibilityError, translate
from compat.project import read_source


ROOT = Path(__file__).resolve().parents[1]
HAL = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet/HAL_STM32F7xx.mpas'


@unittest.skipUnless(HAL.is_file(),'GOZ-Window snapshot is not installed')
class DWTSFRTests(unittest.TestCase):
    def setUp(self):
        self.source = read_source(HAL)[0]
        _, _, self.applied = prepare_fixed_sources([HAL],[self.source],(FIX,))

    def test_exact_hash_is_required_and_composes_with_a_source_edit(self):
        fixed, remaining, applied = prepare_fixed_sources([HAL],[self.source],(FIX,'goz-window-hal-set'))
        self.assertFalse(remaining)
        self.assertEqual(len(fixed[0]),len(self.source))
        self.assertEqual(verify_project([HAL],fixed,applied,TARGET),str(HAL))
        self.assertEqual([row['stage'] for row in applied],['before-preprocess','frontend'])
        with tempfile.TemporaryDirectory() as temp:
            changed = Path(temp)/HAL.name
            changed.write_bytes(HAL.read_bytes()+b' ')
            with self.assertRaisesRegex(ValueError,'FIX001.*goz-window-dwt'):
                prepare_fixed_sources([changed],[read_source(changed)[0]],(FIX,))

    def test_other_cpu_profiles_and_unproven_declarations_remain_blocked(self):
        for target in ('STM32F401RC','STM32H743VI','STM32G030F6'):
            with self.subTest(target=target), self.assertRaisesRegex(ValueError,'requires STM32F767ZI'):
                verify_project([HAL],[self.source],self.applied,target)
        for original,replacement in (('0xE0001000','0xE0001008'), ('DWT_CYCNT : DWord','DWT_CYCNT : Word'),
                                     ('DEMCR     : DWord; absolute 0xE000EDFC; volatile; sfr; far;',
                                      'DEMCR     : DWord; absolute 0xE000EDFC; volatile; sfr;')):
            self.assertIn(original,self.source)
            changed = self.source.replace(original,replacement,1)
            with self.subTest(replacement=replacement), self.assertRaisesRegex(ValueError,'FIX001.*DWord declaration'):
                verify_project([HAL],[changed],self.applied,TARGET)
        with self.assertRaisesRegex(ValueError,'outside HAL_STM32F7xx'):
            verify_project([HAL,Path('Other.mpas')],[self.source,'unit Other; implementation begin DEMCR:=0; end.'],
                           self.applied,TARGET)

    def test_fpc_lowering_keeps_volatile_access_in_the_exact_module(self):
        stop = self.source.index('Var\r\n  ccsidr')
        source = self.source[:stop]+'implementation end.'
        with self.assertRaisesRegex(CompatibilityError,'MP005'):
            translate(source,target=TARGET)
        generated,_ = translate(source,target=TARGET,legacy_dwt_sfr=True)
        for address in ('$E0001000','$E0001004','$E000EDFC'):
            self.assertIn(f'System.LongWord absolute {address};',generated)
        self.assertEqual(generated.count('{$OPTIMIZATION NOCSE}'),1)
        self.assertNotIn(' volatile;',generated)
