"""Check opted-in timer bit aliases and record snapshots with the same names."""

import unittest

from compat import f767_timer_registers as timer
from compat.frontend import CompatibilityError, translate


def convert(body, declaration=''):
    source=f'program Probe; {declaration} begin {body} end.'
    return translate(source,target=timer.TARGET,libraries=(timer.LIBRARY,))[0]


class F767TimerRegisterTests(unittest.TestCase):
    def test_setup_bits_status_flags_and_record_snapshot(self):
        declaration='type TSnapshot=record TIM2_CNT:DWord; end; var State:TSnapshot;'
        code=convert('CEN_TIM2_CR1_bit:=0; TIM2EN_bit:=1; TIM4_CR1.CEN:=1; '
                     'State.TIM2_CNT:=TIM2_CNT; if UIF_TIM4_SR_bit then TIM4_SR.UIF:=0;',declaration)
        self.assertIn('TIM2_CR1 := MikroTimerRegistersF767.TIM2_CR1 and not',code)
        self.assertIn('APCF767TIMERSAPB1ENR := MikroTimerRegistersF767.APCF767TIMERSAPB1ENR or $1',code)
        self.assertIn('TIM4_CR1 := MikroTimerRegistersF767.TIM4_CR1 or $1',code)
        self.assertIn('State.TIM2_CNT:=TIM2_CNT',code)
        self.assertIn('TIM4_SR := $1E5E',code)

    def test_invalid_operation_or_module_symbol_is_rejected(self):
        for body,declaration in (
                ('UIF_TIM2_SR_bit:=1;',''),
                ('CEN_TIM2_CR1_bit:=2;',''),
                ('CEN_TIM2_CR1_bit:=Value;','var Value:Byte;'),
                ('TIM2_CNT:=0;','var TIM2_CNT:DWord;'),
                ('with State do begin TIM2_CNT:=0; end;',
                 'type TSnapshot=record TIM2_CNT:DWord; end; var State:TSnapshot;')):
            with self.subTest(body=body), self.assertRaisesRegex(CompatibilityError,'MP022|MP023'):
                convert(body,declaration)


if __name__=='__main__':
    unittest.main()
