import unittest
from compat.frontend import translate,CompatibilityError,original_location
from test_string_imports import convert


class SignedHexTests(unittest.TestCase):
    def test_string_char_buffer_and_source_map(self):
        src='program P;var S:string[8];B:array[2..9]of char;begin\nLongIntToHex(-1,S);LongIntToHex(-2147483648,B);Missing:=0;end.'
        code,mapping=translate(src,'probe')
        self.assertIn('MikroLongIntToHex(-1,S)',code)
        self.assertIn('MikroLongIntToHex(-2147483648,B)',code)
        line=next(i for i,s in enumerate(code.splitlines(),1) if 'Missing' in s)
        self.assertEqual(original_location(mapping,line,code.splitlines()[line-1].index('Missing')+1),(2,src.splitlines()[1].index('Missing')+1))

    def test_open_string_field_and_import(self):
        self.assertIn('MikroLongIntToHex',translate('program P;procedure F(var S:string);begin LongIntToHex(-1,S);end;begin end.','probe')[0])
        self.assertIn('MikroLongIntToHex',translate('program P;type R=record S:string[8];end;var V:R;begin LongIntToHex(-1,V.S);end.','probe')[0])
        self.assertIn('MikroLongIntToHex',convert('program P;uses Store;begin LongIntToHex(-1,S);end.',
            'unit Store;var S:string[8];implementation end.')[0])

    def test_short_readonly_unknown_and_indirect_destinations_rejected(self):
        for declarations,call in [
            ('var S:string[7];','LongIntToHex(-1,S)'),
            ('var S:array[2..8]of char;','LongIntToHex(-1,S)'),
            ("const S:string[8]='ABCDEFGH';",'LongIntToHex(-1,S)'),
            ('var S:string[8];','LongIntToHex(S)'),
            ('var S:string[8];','LongIntToHex(-1,S,S)'),
            ('var S:string[8];','LongIntToHex(-1,@S)'),
            ('var S:string[8];','LongIntToHex(-1,S[0])'),
            ('var P:^byte;','LongIntToHex(-1,P)'),
            ('','LongIntToHex(-1,Unknown)'),
            ('var S:string[8];','Other.LongIntToHex(-1,S)'),
            ('var S:string[8];procedure MikroLongIntToHex(X:longint;var D:string);begin end;','LongIntToHex(-1,S)'),
            ('var S:string[8];','MikroLongIntToHex(-1,S)'),
        ]:
            with self.subTest(call=call,declarations=declarations),self.assertRaises(CompatibilityError):
                translate('program P;'+declarations+'begin '+call+';end.','probe')


if __name__=='__main__':unittest.main()
