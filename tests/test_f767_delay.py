"""Check normal F767 delay library selection and declaration guards."""

import unittest

from compat.frontend import CompatibilityError, translate
from compat.libraries import resolve_libraries


SOURCE = ('program Probe; var Millis,Rate:DWord; begin '
          'Rate:=Clock_Mhz; Delay_ms(Millis); while true do; end.')


class F767DelayLibraryTests(unittest.TestCase):
    def test_explicit_target_and_normal_unit_injection(self):
        libraries = ['delay-f767']
        code, _ = translate(SOURCE, target='STM32F767ZI', libraries=libraries)
        self.assertIn('MikroDelayF767', code)
        self.assertIn('Rate:=Clock_Mhz',code)
        self.assertIn('Delay_ms(Millis)',code)
        for target in ('STM32F401RC', 'STM32H743VI'):
            with self.subTest(target=target), self.assertRaisesRegex(ValueError,'LIB001.*STM32F767ZI'):
                resolve_libraries(['delay-f767'], target)

    def test_legacy_sources_may_not_shadow_owned_clock_name(self):
        libraries = ['delay-f767']
        with self.assertRaisesRegex(CompatibilityError,'MP023.*Clock_Mhz'):
            translate(SOURCE.replace('Millis,Rate:DWord', 'Millis,Rate,Clock_Mhz:DWord'),
                      target='STM32F767ZI',libraries=libraries)


if __name__ == '__main__':
    unittest.main()
