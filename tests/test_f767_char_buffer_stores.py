import unittest

from compat.frontend import CompatibilityError, translate


class DirectCharBufferStoreTests(unittest.TestCase):
    def convert(self, body, offset='Word'):
        source = (f'program Probe; var Dst:array[12] of Char; Src:string[4]; Index:{offset}; ResultByte:Byte; '
                  f'begin {body} end.')
        return translate(source,target='STM32F767ZI')[0]

    def test_literal_cast_copy_and_word_width(self):
        code = self.convert("Dst[0]:='@'; Dst[Index]:=Byte('*'); Dst[2]:=Src[Index]; Dst[0]:=Dst[1]; Dst[Index+8]:=#13;")
        self.assertIn('Dst[0]:=System.Byte(64)',code)
        self.assertIn('Dst[Index]:=Byte(System.Byte(42))',code)
        self.assertIn('Dst[2]:=Src[Index]',code)
        self.assertIn('Dst[0]:=Dst[1]',code)
        self.assertIn('Dst[System.Word(Index+8)]:=System.Byte(13)',code)

    def test_whole_rhs_operand_and_index_required(self):
        for body,offset in (("Dst[13]:='@';",'Word'),('Dst[0]:=Src[5];','Word'),
                            ('Dst[0]:=Dst[13];','Word'),('Dst[0]:=Src[1]+1;','Word'),
                            ('Dst[Index+9]:=#13;','Word'),('Dst[Index+8]:=#13;','Integer'),
                            ('ResultByte:=Dst[0];','Word')):
            with self.subTest(body=body,offset=offset),self.assertRaisesRegex(CompatibilityError,'MP016'):
                self.convert(body,offset)


if __name__ == '__main__':
    unittest.main()
