from pathlib import Path
import tempfile
import unittest

from compat.delay_cycle_f767 import FIX, TARGET, verify_project
from compat.fixes import prepare_fixed_sources
from compat.frontend import CompatibilityError, translate
from compat.project import read_source


ROOT = Path(__file__).resolve().parents[1]
HAL = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet/HAL_STM32F7xx.mpas'


@unittest.skipUnless(HAL.is_file(),'GOZ-Window snapshot is not installed')
class DelayCycleTests(unittest.TestCase):
    def setUp(self):
        source = read_source(HAL)[0]
        self.source = source
        _, _, self.applied = prepare_fixed_sources([HAL],[source],(FIX,))
        header = 'Procedure Delay_Cycle(Cycle: DWord );'
        first = source.index(header)
        stop = source.index('//\r\nFunction AbsNet',first)
        self.probe = 'unit HAL_STM32F7xx;\r\n'+header+'\r\nimplementation\r\n'+source[first:stop]+'end.'

    def test_requires_exact_hal_and_target(self):
        self.assertEqual(verify_project([HAL],[self.source],self.applied,TARGET),str(HAL))
        with self.assertRaisesRegex(ValueError,'requires STM32F767ZI'):
            verify_project([HAL],[self.source],self.applied,'STM32H743VI')
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/HAL.name
            path.write_bytes(HAL.read_bytes()+b' ')
            with self.assertRaisesRegex(ValueError,'FIX001.*goz-window-delay-cycle'):
                prepare_fixed_sources([path],[read_source(path)[0]],(FIX,))

    def test_signature_and_loop_instruction_changes_are_rejected(self):
        for original,replacement,diagnostic in (
            ('Cycle: DWord','Cycle: Integer','requires Delay_Cycle'),
            ('LSR R0,#2','LSR R0,#3','counter and NOP loop'),
            ('   NOP;','   DMB;','counter and NOP loop'),
            ('   BNE _Loop;','   BEQ _Loop;','counter and NOP loop'),
        ):
            self.assertIn(original,self.probe)
            changed=self.probe.replace(original,replacement,1)
            with self.subTest(replacement=replacement), self.assertRaisesRegex(ValueError,diagnostic):
                verify_project([HAL],[changed],self.applied,TARGET)

    def test_only_the_proven_delay_asm_is_admitted(self):
        with self.assertRaisesRegex(CompatibilityError,'MP009'):
            translate(self.probe,target=TARGET)
        generated,_=translate(self.probe,target=TARGET,legacy_delay_cycle=True)
        self.assertIn('assembler; nostackframe;',generated)
        self.assertIn('lsr.w r0, r0, #2',generated)
        self.assertIn('bne .LCycleDelayLoop',generated)
        another=self.probe[:-4]+'procedure Other; begin asm NOP end; end; end.'
        with self.assertRaisesRegex(CompatibilityError,'MP009'):
            translate(another,target=TARGET,legacy_delay_cycle=True)
