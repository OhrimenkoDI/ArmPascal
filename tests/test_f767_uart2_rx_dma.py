import unittest

from compat.frontend import CompatibilityError, translate
from compat.uart2_rx_dma_f767 import LIBRARY, TARGET


UNIT = '''unit uUSART2DMA;
const UART2LengthResiveBuf=128;
var UART2ResiveBuf:array[UART2LengthResiveBuf+1] of Char;
    UART2StrBuf,UART2EndBuf:Byte;
procedure USART2DMAinit;
function RxRemaining:DWord;
implementation
function RxRemaining:DWord;
begin result:=DMA1_S5NDTR; end;
procedure USART2DMAinit;
begin
  DMA1_S5M0AR:=@UART2ResiveBuf[0];
  DMA1_S5NDTR:=UART2LengthResiveBuf;
  UART2StrBuf:=0;
  UART2EndBuf:=0;
  DMA1_S5CR.EN:=1;
end;
end.
'''


class F767UART2RxDMATests(unittest.TestCase):
    def test_exact_address_and_order(self):
        code,metadata = translate(UNIT,target=TARGET,libraries=(LIBRARY,))
        self.assertTrue(metadata['fixedUART2RxDMABuffer'])
        self.assertIn('array[0..129] of System.Byte absolute $2000EC82',code)
        self.assertIn('result:=APCF767ReadUART2RxCount',code)
        first = code.index('APCF767ProgramUART2Rx(@UART2ResiveBuf[0], System.SizeOf(UART2ResiveBuf), 128)')
        self.assertLess(first,code.index('UART2StrBuf:=0'))
        self.assertLess(code.index('UART2EndBuf:=0'),code.index('APCF767StartUART2Rx'))

    def test_unsupported_layouts_and_order_rejected(self):
        for source in (UNIT.replace('@UART2ResiveBuf[0]','@UART2ResiveBuf[1]'),
                       UNIT.replace('DMA1_S5NDTR:=UART2LengthResiveBuf','DMA1_S5NDTR:=131'),
                       UNIT.replace('[UART2LengthResiveBuf+1]','[127]'),
                       UNIT.replace('[UART2LengthResiveBuf+1]','[1..130]'),
                       UNIT.replace('UART2EndBuf:=0;','UART2EndBuf:=1;'),
                       UNIT.replace('DMA1_S5CR.EN:=1','DMA1_S6CR.EN:=1'),
                       UNIT.replace('procedure USART2DMAinit;\nbegin',
                                    'procedure USART2DMAinit;\nvar UART2ResiveBuf:array[129] of Char;\nbegin')):
            with self.subTest(source=source),self.assertRaisesRegex(CompatibilityError,'MP044'):
                translate(source,target=TARGET,libraries=(LIBRARY,))

    def test_shuttle_contract_and_overlapping_buffer_rejection(self):
        from compat.armbuild import board_sources
        from compat.targets import get_target

        source = UNIT.replace('Buf=128;', 'Buf=250;')
        code, metadata = translate(source,target=TARGET,libraries=(LIBRARY,),uart2_rx_dtcm_layout='goz-shuttle')
        self.assertTrue(metadata['fixedUART2RxDMABuffer'])
        self.assertIn('array[0..251] of System.Byte absolute $2000EBC8',code)
        self.assertIn('APCF767ProgramUART2Rx(@UART2ResiveBuf[0], System.SizeOf(UART2ResiveBuf), 250)',code)
        with self.assertRaisesRegex(CompatibilityError,'MP044.*130-byte'):
            translate(source,target=TARGET,libraries=(LIBRARY,))
        with self.assertRaisesRegex(CompatibilityError,'MP044.*252-byte'):
            translate(UNIT,target=TARGET,libraries=(LIBRARY,),uart2_rx_dtcm_layout='goz-shuttle')
        with self.assertRaisesRegex(ValueError,'MP045.*overlap'):
            board_sources(get_target(TARGET),fixed_dtcm_record=True,fixed_uart2_rx=True,
                          fixed_uart5_rx=True,dtcm_layout='goz-shuttle')

    def test_g2t_uses_different_odd_byte_address_and_rejects_mismatched_declarations(self):
        code, metadata = translate(UNIT,target=TARGET,libraries=(LIBRARY,),uart2_rx_dtcm_layout='goz-g2t')
        self.assertTrue(metadata['fixedUART2RxDMABuffer'])
        self.assertIn('array[0..129] of System.Byte absolute $2000D5BF',code)
        self.assertIn('APCF767ProgramUART2Rx(@UART2ResiveBuf[0], System.SizeOf(UART2ResiveBuf), 128)',code)
        wrong_length = UNIT.replace('UART2LengthResiveBuf=128;', 'UART2LengthResiveBuf=250;')
        with self.assertRaisesRegex(CompatibilityError,'MP044.*130-byte'):
            translate(wrong_length,target=TARGET,libraries=(LIBRARY,),uart2_rx_dtcm_layout='goz-g2t')
        wrong_count = UNIT.replace('DMA1_S5NDTR:=UART2LengthResiveBuf', 'DMA1_S5NDTR:=127')
        with self.assertRaisesRegex(CompatibilityError,'MP044.*128 byte transfers'):
            translate(wrong_count,target=TARGET,libraries=(LIBRARY,),uart2_rx_dtcm_layout='goz-g2t')

    def test_linked_storage_has_no_absolute_address(self):
        source = UNIT.replace('UART2', 'USART2')
        code, metadata = translate(source, target=TARGET, libraries=(LIBRARY,), uart2_rx_dtcm_layout='aero15t')
        self.assertFalse(metadata['fixedUART2RxDMABuffer'])
        self.assertIn('USART2ResiveBuf:array[0..129] of System.Byte;', code)
        self.assertIn('APCF767ProgramUART2Rx(@USART2ResiveBuf[0], System.SizeOf(USART2ResiveBuf), 128)', code)
        for changed in (
            source.replace('@USART2ResiveBuf[0]', '@USART2ResiveBuf[1]'),
            source.replace('USART2EndBuf:=0;', 'USART2EndBuf:=1;'),
            source.replace(' of Char;', ' of Char; absolute $20020000;'),
        ):
            with self.subTest(changed=changed), self.assertRaisesRegex(CompatibilityError, 'MP044'):
                translate(changed, target=TARGET, libraries=(LIBRARY,), uart2_rx_dtcm_layout='aero15t')

    def test_requires_explicit_f767_library(self):
        with self.assertRaisesRegex(CompatibilityError,'MP016'):
            translate(UNIT,target=TARGET)
        with self.assertRaisesRegex(ValueError,'LIB001'):
            translate(UNIT,target='STM32F401RC',libraries=(LIBRARY,))


if __name__ == '__main__':
    unittest.main()
