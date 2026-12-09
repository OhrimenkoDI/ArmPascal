from pathlib import Path
import tempfile
import unittest

from compat.fixes import prepare_fixed_sources
from compat.frontend import CompatibilityError, translate
from compat.project import read_source
from compat.sqrt_f4_f767 import FIX, TARGET, verify_project


ROOT = Path(__file__).resolve().parents[1]
HAL = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet/HAL_STM32F7xx.mpas'
HARDWARE = 'VFPV3_D16'


@unittest.skipUnless(HAL.is_file(),'GOZ-Window snapshot is not installed')
class SqrtF4Tests(unittest.TestCase):
    def setUp(self):
        self.source = read_source(HAL)[0]
        _, _, self.applied = prepare_fixed_sources([HAL],[self.source],(FIX,))
        header = 'Function SQRT_F4(f_in : real) : real;'
        first = self.source.index(header)
        stop = self.source.index('\r\nend;',first)+len('\r\nend;')
        self.probe = 'unit HAL_STM32F7xx;\r\n'+header+'\r\nimplementation\r\n'+self.source[first:stop]+'\r\nend.'

    def test_requires_exact_hal_target_and_hardware_fpu(self):
        self.assertEqual(verify_project([HAL],[self.source],self.applied,TARGET,HARDWARE),str(HAL))
        for target,fpu,diagnostic in (('STM32H743VI',HARDWARE,'requires STM32F767ZI'),
                                      (TARGET,'SOFT','requires the hardware FPU')):
            with self.subTest(target=target,fpu=fpu), self.assertRaisesRegex(ValueError,diagnostic):
                verify_project([HAL],[self.source],self.applied,target,fpu)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/HAL.name
            path.write_bytes(HAL.read_bytes()+b' ')
            with self.assertRaisesRegex(ValueError,'FIX001.*goz-window-sqrt-f4'):
                prepare_fixed_sources([path],[read_source(path)[0]],(FIX,))

    def test_unverified_signature_and_instruction_changes_are_rejected(self):
        for before,after,diagnostic in (
            ('f_in : real','f_in : extended','requires SQRT_F4'),
            ('VSQRT.F32 S0, S0','VSQRT.F64 D0, D0','requires the proven SQRT_F4'),
            ('VSTR.32 S0, [R0, #0]','VSTR.32 S0, [R0, #4]','requires the proven SQRT_F4'),
        ):
            self.assertIn(before,self.probe)
            changed = self.probe.replace(before,after,1)
            with self.subTest(change=after), self.assertRaisesRegex(ValueError,diagnostic):
                verify_project([HAL],[changed],self.applied,TARGET,HARDWARE)

    def test_only_the_two_verified_sqrt_blocks_are_admitted(self):
        with self.assertRaisesRegex(CompatibilityError,'MP009'):
            translate(self.probe,target=TARGET)
        generated,_ = translate(self.probe,target=TARGET,legacy_sqrt_f4=HARDWARE)
        self.assertIn('Result:=System.Sqrt(f_in);',generated)
        self.assertNotIn('asm',generated.lower())
        extra_asm = self.probe[:-4]+'procedure Other; begin asm NOP end; end; end.'
        with self.assertRaisesRegex(CompatibilityError,'MP009'):
            translate(extra_asm,target=TARGET,legacy_sqrt_f4=HARDWARE)
