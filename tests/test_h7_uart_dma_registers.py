import unittest

from compat.frontend import CompatibilityError, translate
from compat.libraries import resolve_libraries

LIBRARY = 'uart-dma-registers-h7'


class H7UartDmaRegisterTests(unittest.TestCase):
    def convert(self, body):
        return translate('program P;begin '+body+' end.', target='STM32H743VI', libraries=[LIBRARY])[0]

    def test_write_only_actions_and_peripheral_address(self):
        code = self.convert('ORECF_UART4_ICR_bit:=1;DMA2_S3PAR:=@UART4_RDR;')
        self.assertIn('MikroUartDmaRegistersH7.UART4_ICR := $8', code)
        self.assertIn('DMA2_S3PAR:=System.PtrUInt(@UART4_RDR)', code)
        self.assertNotIn('UART4_ICR or', code)

    def test_status_reads_remain_separate(self):
        code = self.convert('if (TC_UART4_ISR_bit=1) and (IDLE_UART4_ISR_bit=1) then Nop;')
        self.assertEqual(code.count('MikroCompat.__APCVolatileLoad32(@MikroUartDmaRegistersH7.UART4_ISR)'), 2)

    def test_access_policy_and_target_guard(self):
        for body in ('if ORECF_UART4_ICR_bit=1 then Nop;', 'TC_UART4_ISR_bit:=1;', 'RXFRQ_UART4_RQR_bit:=0;'):
            with self.subTest(body=body), self.assertRaisesRegex(CompatibilityError,'MP024'):
                self.convert(body)
        with self.assertRaisesRegex(ValueError,'LIB001'):
            resolve_libraries([LIBRARY], 'STM32F767ZI')

    def test_h743_numeric_zero_clears_exact_pointer_bindings(self):
        code, _ = translate('program P;var A:^array[4] of Byte; B:^Byte;begin A:=0; B:=$0;end.',
                             target='STM32H743VI')
        self.assertIn('A:=nil; B:=nil;', code)
        with self.assertRaisesRegex(CompatibilityError,'MP019.*D2 SRAM'):
            translate('program P;var A:^array[4] of Byte;begin A:=$20000000;end.', target='STM32H743VI')
