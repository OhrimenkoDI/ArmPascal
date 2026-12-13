import unittest

from compat.frontend import CompatibilityError, translate


class ReadTransferComplete(unittest.TestCase):
    def test_only_readable_when_explicitly_selected(self):
        for target in ('STM32H743VI', 'STM32H723ZG'):
            name = 'TCIF6_DMA2_HISR_bit'
            source = f'program P;var X:DWord; begin if {name}<>0 then X:=1; end.'
            self.assertNotIn('__APCVolatileLoad32', translate(source, target=target)[0])
            self.assertIn('__APCVolatileLoad32(@MikroUartDmaRegistersH7.DMA2_HISR) shr 21',
                          translate(source, target=target, libraries=['uart-dma-registers-h7'])[0])

    def test_action_and_unchecked_access_are_rejected(self):
        for body in ('TCIF6_DMA2_HISR_bit:=1;', 'TCIF1_DMA1_LISR_bit:=0;',
                     'X:=DWord(@TCIF0_DMA2_LISR_bit);', 'Inc(TCIF7_DMA1_HISR_bit);'):
            with self.subTest(body=body), self.assertRaisesRegex(CompatibilityError, 'MP024'):
                translate('program P;var X:DWord; begin '+body+' end.', target='STM32H743VI',
                          libraries=['uart-dma-registers-h7'])
