import unittest
from compat.frontend import translate,CompatibilityError,original_location
from test_string_imports import convert


class FloatFormatTests(unittest.TestCase):
    def test_direct_buffers_open_fields_and_imports(self):
        cases=['program P;var S:string[17];begin FloatToStr(1.0,S);end.',
            'program P;var S:array[2..18]of char;begin FloatToStr(1.0,S);end.',
            'program P;procedure F(var S:string);begin FloatToStr(1.0,S);end;begin end.',
            'program P;type R=record S:string[17];end;var V:R;begin FloatToStr(1.0,V.S);end.']
        for src in cases:self.assertIn('MikroFloatToStr',translate(src)[0])
        self.assertIn('MikroFloatToStr',convert('program P;uses Store;begin FloatToStr(1.0,S);end.',
            'unit Store;var S:string[17];implementation end.')[0])

    def test_source_map_and_minimum_capacity(self):
        src='program P;var S:string[7];begin\nFloatToStr(0.0,S);Missing:=0;end.'
        code,mapping=translate(src)
        self.assertEqual(original_location(mapping,2,code.splitlines()[1].index('Missing')+1),(2,src.splitlines()[1].index('Missing')+1))

    def test_unsafe_calls_rejected(self):
        for decl,call in [
            ('var S:string[6];','FloatToStr(1.0,S)'),
            ("const S:string[17]='X';",'FloatToStr(1.0,S)'),
            ('var S:string[17];','FloatToStr(S)'),
            ('var S:string[17];','FloatToStr(1.0,S,S)'),
            ('var S:string[17];','FloatToStr(1.0,@S)'),
            ('var S:string[17];','FloatToStr(1.0,S[0])'),
            ('var P:^byte;','FloatToStr(1.0,P)'),
            ('','FloatToStr(1.0,Unknown)'),
            ('var S:string[17];','UnitName.FloatToStr(1.0,S)'),
            ('var S:string[17];','MikroFloatToStr(1.0,S)'),
            ('var S:string[17];procedure MikroFloatToStr(V:real;var D:string);begin end;','FloatToStr(1.0,S)'),
        ]:
            with self.subTest(call=call,decl=decl),self.assertRaises(CompatibilityError):
                translate('program P;'+decl+'begin '+call+';end.')


if __name__=='__main__':unittest.main()
