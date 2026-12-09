from pathlib import Path
import unittest

from compat.frontend import CompatibilityError, translate
from compat.project import read_source


ROOT = Path(__file__).resolve().parents[1]
HAL = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet/HAL_STM32F7xx.mpas'
TARGET = 'STM32F767ZI'


class BarrierSeparatorTests(unittest.TestCase):
    @unittest.skipUnless(HAL.is_file(),'GOZ-Window snapshot is not installed')
    def test_hal_tokens_remain_unchanged(self):
        source = read_source(HAL)[0]
        first = source.index('\r\nProcedure __DSB();')+2
        stop = source.index('//              R0     R1',first)
        code = 'program BarrierProbe;\r\n'+source[first:stop]+'begin __DSB(); __ISB(); end.'
        generated,_ = translate(code,target=TARGET)
        self.assertIn('dsb ; // #$0f;',generated)
        self.assertIn('isb ; // #$0f;',generated)

    def test_existing_operand_free_blocks_accept_one_trailing_separator(self):
        for body in ('dsb','isb ;','dmb\n dsb\n isb ;'):
            with self.subTest(body=body):
                generated,_ = translate(f'program BarrierProbe; begin asm {body} end; end.',target=TARGET)
                self.assertIn(body,generated)

    def test_other_assembler_stays_outside_this_grammar(self):
        for body in ('dsb #15 ;','dsb SY ;','dsb ; ;','dsb ; isb','nop ;','label1: dsb ;',
                     'dsb ;\n mov r0,r1','dsb isb ;',';','dsb\n ;'):
            with self.subTest(body=body), self.assertRaisesRegex(CompatibilityError,'MP009'):
                translate(f'program BarrierProbe; begin asm {body} end; end.',target=TARGET)
