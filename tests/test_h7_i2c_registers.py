import unittest

from compat.frontend import CompatibilityError, translate


TARGET = 'STM32H743VI'
LIBRARIES = ('i2c-registers-h7', 'uart-dma-registers-h7')


class H7I2CRegisterTests(unittest.TestCase):
    def test_explicit_dma_alias_and_command_register(self):
        source = ('program P; var EN:sbit at I2C1_CR1.B0; C:sbit at I2C1_ICR.B4; '
                  'DMDIS_DMA1_S0FCR_bit:sbit at DMA1_S0FCR.B2; '
                  'begin EN:=1; C:=1; DMDIS_DMA1_S0FCR_bit:=0; end.')
        code, mapping = translate(source, target=TARGET, libraries=LIBRARIES)
        self.assertIn('__APCVolatileStore32(@MikroI2CRegistersH7.I2C1_ICR, $10)', code)
        self.assertNotIn('__APCVolatileLoad32(@MikroI2CRegistersH7.I2C1_ICR', code)
        self.assertIn('__APCVolatileStore32(@MikroUartDmaRegistersH7.DMA1_S0FCR', code)
        self.assertFalse(mapping['requiresGPIO'])

    def test_checked_access_policies_and_exact_dma_alias(self):
        for register, bit, use in (
            ('I2C1_CR1', 31, 'F:=1'),
            ('I2C1_ISR', 4, 'F:=1'),
            ('I2C1_ICR', 4, 'if F=1 then X:=1'),
            ('I2C1_CR1', 0, 'F:=X'),
        ):
            source = f'program P; var F:sbit at {register}.B{bit}; X:Word; begin {use}; end.'
            with self.subTest(register=register, bit=bit, use=use), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                translate(source, target=TARGET, libraries=LIBRARIES)
        conflict = 'program P; var DMDIS_DMA1_S0FCR_bit:sbit at DMA1_S0FCR.B1; begin end.'
        with self.assertRaisesRegex(CompatibilityError, 'MP023'):
            translate(conflict, target=TARGET, libraries=LIBRARIES)
