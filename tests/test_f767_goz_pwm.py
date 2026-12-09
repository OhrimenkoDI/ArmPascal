"""Check explicit registration and scope of the GOZ-Window PWM library."""

import unittest

from compat.frontend import translate
from compat.libraries import resolve_libraries


TARGET = 'STM32F767ZI'
OPTION = 'pwm-goz-f767'
PWM_SOURCE = '''program Probe;
begin
  PWM_TIM1_Start(_PWM_CHANNEL1,@_GPIO_MODULE_TIM1_PA9);
end.
'''


class F767GozPwmTests(unittest.TestCase):
    def test_explicit_option_selects_pwm_and_clock_reader(self):
        libraries = resolve_libraries([OPTION],TARGET)
        self.assertEqual([library.id for library in libraries],['delay-f767',OPTION])
        generated,_ = translate(PWM_SOURCE,target=TARGET,libraries=[OPTION])
        self.assertIn('MikroPWMGozF767',generated)
        self.assertIn('MikroDelayF767',generated)
        self.assertNotIn('MikroClockHse8F767',generated)

    def test_shuttle_start_pairs_use_the_same_explicit_library(self):
        support = resolve_libraries([OPTION],TARGET)[-1]
        for timer,channel,pin in ((2,1,'PA5'),(3,1,'PA6'),(5,1,'PA0'),(9,1,'PE5'),(9,2,'PE6')):
            call = f'PWM_TIM{timer}_Start'
            descriptor = f'_GPIO_MODULE_TIM{timer}_{pin}'
            with self.subTest(timer=timer,channel=channel,pin=pin):
                self.assertIn(call.casefold(),support.names)
                self.assertIn(descriptor.casefold(),support.names)
                source = f'program Probe; begin {call}(_PWM_CHANNEL{channel},@{descriptor}); end.'
                generated,_ = translate(source,target=TARGET,libraries=[OPTION])
                self.assertIn('MikroPWMGozF767',generated)
                generated,_ = translate(source,target=TARGET)
                self.assertNotIn('MikroPWMGozF767',generated)

    def test_requires_f767_and_does_not_inject_by_default(self):
        for target in ('STM32F401RC','STM32H743VI'):
            with self.subTest(target=target), self.assertRaisesRegex(ValueError,'LIB001.*STM32F767ZI'):
                resolve_libraries([OPTION],target)
        self.assertFalse(resolve_libraries([],TARGET))


if __name__=='__main__':
    unittest.main()
