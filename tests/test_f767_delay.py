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


    def test_h7_delay_selects_explicit_external_clock_and_clock_tree(self):
        for target in ('STM32H743VI','STM32H723ZG'):
            libraries = resolve_libraries(['delay-hse25-h7'], target)
            self.assertEqual([library.id for library in libraries], ['clock-tree-h7','delay-hse25-h7'])
            code, _ = translate('program P;begin Delay_ms(2);end.', target=target,
                                libraries=['delay-hse25-h7'])
            self.assertIn('MikroClockTreeH7', code)
        with self.assertRaisesRegex(ValueError,'LIB001'):
            resolve_libraries(['delay-hse25-h7'],'STM32F767ZI')


if __name__ == '__main__':
    unittest.main()
