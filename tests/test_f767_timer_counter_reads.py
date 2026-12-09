import unittest

from compat.device_memory import uses_device_memory
from compat.frontend import CompatibilityError, tokenize, translate


PREFIX = ('program Probe; var State:DWord; '
          'Five:sbit at State.B3; Two:sbit at State.B4; Three:sbit at State.B5; ')
BODY = 'Five:=CEN_TIM5_CR1_bit; Two:=CEN_TIM2_CR1_bit; Three:=CEN_TIM3_CR1_bit;'


def convert(body=BODY, prefix=PREFIX, target='STM32F767ZI'):
    return translate(prefix+'begin '+body+' end.', target=target)


class TimerCounterReadsTests(unittest.TestCase):
    def test_exact_f767_sources_write_existing_ram_bits_in_sequence(self):
        code, mapping = convert()
        self.assertTrue(mapping['requiresDeviceMemory'])
        self.assertTrue(mapping['requiresRAMBits'])
        offsets = []
        for timer, bit in ((5, 3), (2, 4), (3, 5)):
            line = (f'APCWriteRAMBit(System.PtrUInt(@State), 32, {bit}, '
                    f'APCDeviceMemory.APCF767Timer{timer}CounterEnabled())')
            self.assertEqual(code.count(line), 1)
            offsets.append(code.index(line))
        self.assertEqual(offsets, sorted(offsets))

    def test_source_has_no_write_address_or_generic_integer_access(self):
        for body in ('CEN_TIM2_CR1_bit:=0;', 'CEN_TIM3_CR1_bit:=Five;',
                     'Consume(@CEN_TIM5_CR1_bit);', 'State:=CEN_TIM2_CR1_bit;',
                     'Five:=CEN_TIM5_CR1_bit or 1;', 'if CEN_TIM5_CR1_bit=1 then Halt;'):
            with self.subTest(body=body), self.assertRaisesRegex(CompatibilityError,'MP022.*read-only'):
                convert(body)
        with self.assertRaisesRegex(CompatibilityError,'MP022.*read-only'):
            convert('CEN_TIM5_CR1_bit:=1;', prefix='program Probe; ')
        with self.assertRaisesRegex(CompatibilityError,'MP022.*read-only'):
            convert('OutputBit:=CEN_TIM5_CR1_bit;',
                    prefix='program Probe; var OutputBit:sbit at GPIOA_ODR.B2; ')

    def test_reject_unknown_timer_bit_target_or_local_shadow(self):
        for unknown in ('CEN_TIM4_CR1_bit', 'UDIS_TIM5_CR1_bit'):
            with self.subTest(unknown=unknown), self.assertRaisesRegex(CompatibilityError,'MP022'):
                convert(f'Five:={unknown};')
        with self.assertRaisesRegex(CompatibilityError,'MP022.*conflicts'):
            convert(prefix=PREFIX+' CEN_TIM5_CR1_bit:Byte; ')
        with self.assertRaisesRegex(CompatibilityError,'MP022'):
            convert('OutputBit:=CEN_TIM2_CR1_bit;', target='STM32F401RC',
                    prefix='program Probe; var OutputBit:sbit at GPIOA_ODR.B2; ')
        for target in ('STM32F401RC', 'STM32H743VI'):
            self.assertFalse(uses_device_memory(tokenize(BODY), target))


if __name__ == '__main__':
    unittest.main()
