import unittest

from compat.frontend import CompatibilityError, translate
from compat.goz_window_uart5_rx import TARGET


UNIT = '''unit uUART5DMA;
const UART5LengthResiveBuf=128;
var UART5ResiveBuf:array[UART5LengthResiveBuf+1] of Char;
    UART5StrBuf, UART5EndBuf:Byte;
procedure UART5DMAinit;
implementation
procedure UART5DMAinit;
begin
  DMA1_S0CR.CIRC := 1;
  DMA1_S0M0AR := @UART5ResiveBuf[0];
  DMA1_S0NDTR := UART5LengthResiveBuf;
  UART5StrBuf := 0;
  UART5EndBuf := 0;
  DMA1_S0CR.EN := 1;
end;
end.
'''


class F767UART5RxDMATests(unittest.TestCase):
    def test_exact_address_and_order(self):
        code, metadata = translate(UNIT,target=TARGET,goz_window_uart5_rx=True)
        self.assertTrue(metadata['fixedUART5RxDMABuffer'])
        self.assertIn('array[0..129] of System.Byte absolute $2000EB94',code)
        source = code.index('System.PLongWord($4002601C)^ := System.PtrUInt(@UART5ResiveBuf[0])')
        self.assertLess(source,code.index('System.PLongWord($40026014)^ := 128'))
        self.assertLess(code.index('UART5EndBuf := 0'),code.index('^ or 1;'))

    def test_incomplete_or_changed_layout_is_rejected(self):
        for changed in (
            UNIT.replace('@UART5ResiveBuf[0]','@UART5ResiveBuf[1]'),
            UNIT.replace('UART5LengthResiveBuf=128','UART5LengthResiveBuf=127'),
            UNIT.replace('UART5StrBuf, UART5EndBuf:Byte','UART5StrBuf, UART5EndBuf:Word'),
            UNIT.replace('DMA1_S0CR.EN := 1','DMA1_S1CR.EN := 1'),
            UNIT.replace('procedure UART5DMAinit;\nbegin',
                         'procedure UART5DMAinit;\nvar UART5ResiveBuf:array[129] of Char;\nbegin'),
        ):
            with self.subTest(changed=changed), self.assertRaisesRegex(CompatibilityError,'MP045'):
                translate(changed,target=TARGET,goz_window_uart5_rx=True)
        with self.assertRaisesRegex(CompatibilityError,'MP045'):
            translate(UNIT,target='STM32F401RC',goz_window_uart5_rx=True)


if __name__ == '__main__':
    unittest.main()
