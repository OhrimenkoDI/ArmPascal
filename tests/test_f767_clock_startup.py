"""Ensure the Nucleo startup is explicit and target-scoped."""

import unittest

from compat.frontend import translate
from compat.libraries import resolve_libraries


SOURCE = 'program Probe; begin while true do; end.'


class F767StartupLibraryTests(unittest.TestCase):
    def test_explicit_option_injects_startup_unit(self):
        default, _ = translate(SOURCE, target='STM32F767ZI')
        explicit, _ = translate(SOURCE, target='STM32F767ZI', libraries=['clock-hse8-f767'])
        self.assertNotIn('MikroClockHse8F767', default)
        self.assertIn('MikroClockHse8F767', explicit)

    def test_refuses_other_devices(self):
        for target in ('STM32F401RC', 'STM32H743VI'):
            with self.subTest(target=target), self.assertRaisesRegex(ValueError,'LIB001.*STM32F767ZI'):
                resolve_libraries(['clock-hse8-f767'],target)


if __name__ == '__main__':
    unittest.main()
