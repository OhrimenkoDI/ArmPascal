import unittest
from compat.frontend import CompatibilityError, translate


class StrToWordTests(unittest.TestCase):
    def test_direct_buffers_and_var_parameter(self):
        source=('program P; var s:string[5]; a:array[8] of Char; w:word; '
                'function Parse(var text:string):word; begin Result:=StrToWord(text); end; '
                'begin w:=StrToWord(s); w:=StrToWord(a); end.')
        result,_=translate(source)
        for name in ('text','s','a'):
            self.assertIn(f'MikroStrings.MikroStrToWord({name})',result)

    def test_guards_unknown_sources_and_arguments(self):
        for call in ("StrToWord('123')",'StrToWord(1)','StrToWord(s,s)','StrToWord(s[0])','U.StrToWord(s)'):
            with self.subTest(call=call),self.assertRaises(CompatibilityError):
                translate(f'program P; var s:string[5]; w:word; begin w:={call}; end.')

    def test_preserves_user_declaration(self):
        source=('program P; var s:string[5]; w:word; '
                'function StrToWord(var text:string):word; begin Result:=42; end; '
                'begin w:=StrToWord(s); end.')
        result,_=translate(source)
        self.assertIn('w:=StrToWord(s);',result)
        self.assertNotIn('MikroStrings.MikroStrToWord',result)


if __name__ == '__main__':
    unittest.main()
