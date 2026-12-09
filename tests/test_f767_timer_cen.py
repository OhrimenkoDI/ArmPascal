"""Check the direct F767 timer control field and reject ambiguous forms."""
import unittest

from compat.frontend import CompatibilityError, translate


def convert(statements, declarations='var Ready:DWord;', target='STM32F767ZI'):
    source = f'program Probe; {declarations} begin {statements} end.'
    return translate(source, target=target)[0]


class TimerCounterEnableTests(unittest.TestCase):
    def test_select_known_timer_and_access_direction(self):
        for timer in (2,3,5):
            with self.subTest(timer=timer):
                bit = f'TIM{timer}_CR1.CEN'
                result = convert(f'if {bit}=0 then Ready:=1; {bit}:=1; {bit}:=0;')
                self.assertIn('APCDeviceMemory',result)
                self.assertIn(f'APCF767Timer{timer}CounterEnabled()',result)
                self.assertIn(f'APCF767SetTimer{timer}CounterEnabled(1)',result)
                self.assertIn(f'APCF767SetTimer{timer}CounterEnabled(0)',result)

    def test_reject_other_values_and_complex_contexts(self):
        for statement in ('TIM3_CR1.CEN:=2;', 'TIM3_CR1.CEN:=Ready;',
                          'Ready:=F(@TIM3_CR1.CEN);', 'if X.TIM3_CR1.CEN=0 then Ready:=1;'):
            with self.subTest(statement=statement), self.assertRaisesRegex(CompatibilityError,'MP022'):
                convert(statement)

    def test_reject_shadowed_register_and_with_member(self):
        with self.assertRaisesRegex(CompatibilityError,'MP022.*conflicts'):
            convert('if TIM3_CR1.CEN=0 then Ready:=1;', 'var Ready,TIM3_CR1:DWord;')
        with self.assertRaisesRegex(CompatibilityError,'MP022.*WITH'):
            convert('with Rec do begin TIM3_CR1.CEN:=0; end;',
                    'type R=record X:DWord; end; var Ready:DWord; Rec:R;')


if __name__ == '__main__':
    unittest.main()
