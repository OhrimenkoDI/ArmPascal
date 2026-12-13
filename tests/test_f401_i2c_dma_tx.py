"""F401 DMA1 byte-array proof boundaries and rejected escapes."""
import unittest
from compat.frontend import translate, CompatibilityError


LIBS = ['dma1-config-f401','dma1-buffers-f401','i2c1-f401']
SRC = """program ByteProbe;
var Results: array[0..1] of DWord;
    Block: array[-1..10] of byte;
procedure Bind(tag:Word; payload:^Byte; lengthByte:Byte);
begin
  DMA1_S7PAR := @I2C1_DR;
  DMA1_S7M0AR := payload;
  DMA1_S7NDTR := lengthByte;
end;
begin
  Bind(16,@Block[-1],7);
  Results[0]:=37;
  Results[1]:=$600D0099;
  while true do;
end.
"""


def convert(source, libs=LIBS):
    return translate(source,'ByteProbe.mpas',target='STM32F401RC',libraries=libs)[0]


class F401I2CTxTests(unittest.TestCase):
    def test_exact_capacity_and_negative_base(self):
        for index,count in [(-1,12),(0,11),(10,1)]:
            with self.subTest(index=index,count=count):
                text=convert(SRC.replace('[-1],7',f'[{index}],{count}'))
                self.assertIn(f'System.PtrUInt(@Block[{index}])',text)
                self.assertIn(f'lengthByte <> {count}',text)
                self.assertIn('System.SizeOf(Block) <> 12',text)
                self.assertEqual(text.count('__APCVolatileLoad32('),3)
                self.assertEqual(text.count('__APCVolatileStore32('),3)
                self.assertIn('APCDMA1Streams[7].M0AR',text)
                self.assertIn('APCDMA1Streams[7].NDTR',text)

    def test_names_and_repeated_calls(self):
        call='Bind(16,@Block[-1],7);'
        text=convert(SRC.replace(call,call+call).replace('payload','dataX').replace('lengthByte','n'))
        self.assertIn('System.PtrUInt(dataX)',text)
        self.assertIn('n <> 7',text)

    def test_bounds_and_types(self):
        for arg in ('[-2],1','[-1],0','[10],2','[11],1','[0],12','[-1],256',
                    '[-1],1.0','[-1],$07','[-1],X','[-1],2+1','[-1],-1'):
            with self.subTest(arg=arg),self.assertRaisesRegex(CompatibilityError,'MP037'):
                convert(SRC.replace('[-1],7',arg))
        for before,after in [('of byte','of word'),('^Byte','^Word'),('lengthByte:Byte','lengthByte:Word'),
                             ('payload:^','var payload:^'),('DMA1_S7NDTR','DMA1_S5NDTR'),
                             ('@Block[-1]','nil'),('Bind(16,@Block[-1],7);','')]:
            with self.subTest(before=before),self.assertRaisesRegex(CompatibilityError,'MP037'):
                convert(SRC.replace(before,after))

    def test_no_escape_or_mutation(self):
        for bad in ('inc(payload)','payload:=nil','X:=payload','Y:=@payload','Pass(payload)',
                    'dec(lengthByte)','lengthByte:=8','Pass(lengthByte)','X:=@lengthByte'):
            with self.subTest(bad=bad),self.assertRaisesRegex(CompatibilityError,'MP037'):
                convert(SRC.replace('  DMA1_S7PAR',bad+'; DMA1_S7PAR'))
        for bad in ('X:=@Bind;', 'Bind(17,@Block[1],1);'):
            with self.subTest(bad=bad),self.assertRaisesRegex(CompatibilityError,'MP037'):
                convert(SRC.replace('Results[0]',bad+' Results[0]'))

    def test_shadowed_storage(self):
        for place in ('begin\n  DMA1_S7PAR','begin\n  Bind'):
            src=SRC.replace(place,'var Block:array[-1..10] of Byte; '+place)
            with self.subTest(place=place),self.assertRaisesRegex(CompatibilityError,'MP037'):
                convert(src)

    def test_no_word_fallback_for_split_intent(self):
        src=SRC.replace('array[-1..10] of byte','array[0..11] of Word')
        src=src.replace(':= payload;',':= @Block[0];').replace(':= lengthByte;',':= 4;')
        src=src.replace('@I2C1_DR;', '@I2C1_DR; nop;')
        with self.assertRaisesRegex(CompatibilityError,'MP037'):
            convert(src)

    def test_start_still_rejected(self):
        src=SRC.replace(':= lengthByte;',':= lengthByte; EN_DMA1_S7CR_bit:=1;')
        with self.assertRaisesRegex(CompatibilityError,'MP038'):
            convert(src,LIBS+['tim3-registers-f401','dma1-start-f401'])
        with self.assertRaisesRegex(CompatibilityError,'MP038'):
            convert(src)
