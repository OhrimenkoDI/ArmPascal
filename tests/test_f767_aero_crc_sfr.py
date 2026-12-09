import unittest

from compat.frontend import CompatibilityError, translate
from compat.goz_window_device_sfr import AERO_CRC_ROLE, TARGET


class F767CRCRegisterTests(unittest.TestCase):
    def test_control_bits_require_verified_fields_and_values(self):
        for statement in (
            'CRC_CR.B3 := 1',
            'CRC_CR.B7 := 2',
            'CRC_CR.B7 := 1 + 1',
            'CRC_CR.B0 := 0',
            'RCC_AHB1ENR.CRCEN := 0',
            'P := @CRC_INIT',
            'P := @CRC_DR + 4',
        ):
            unit = f'unit uEtherFun; var P: ^DWord; implementation procedure Poke; begin {statement}; end; end.'
            with self.subTest(statement=statement), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                translate(unit, target=TARGET, goz_window_device_sfr=AERO_CRC_ROLE)

    def test_register_bindings_are_target_specific(self):
        unit = 'unit uEtherFun; implementation procedure Poke; begin CRC_CR.B7 := 1; end; end.'
        with self.assertRaisesRegex(ValueError, 'requires STM32F767ZI'):
            translate(unit, target='STM32F401RC', goz_window_device_sfr=AERO_CRC_ROLE)


if __name__ == '__main__':
    unittest.main()
