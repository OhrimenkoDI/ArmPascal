import unittest
from compat.frontend import CompatibilityError, translate


class StrToIntTests(unittest.TestCase):
    def test_numeric_result_from_known_buffers(self):
        source=('program P; var s:string[6]; a:array[8] of Char; n:integer; '
                'function Parse(var text:string):integer; begin Result:=StrToInt(text); end; '
                'begin n:=StrToInt(s) + StrToInt(a); end.')
        result,_=translate(source)
        for name in ('text','s','a'):
            self.assertIn(f'MikroStrings.MikroStrToInt({name})',result)

    def test_reserves_bare_built_in_only_for_supported_storage(self):
        for call in ("StrToInt('-123')",'StrToInt(1)','StrToInt(s,s)','StrToInt(s[0])','U.StrToInt(s)'):
            with self.subTest(call=call),self.assertRaises(CompatibilityError):
                translate(f'program P; var s:string[6]; n:integer; begin n:={call}; end.')
        result,_=translate('program P; uses U; var s:string[6]; n:integer; begin n:=U.StrToInt(s); end.',
                           project_routines={'strtoint'})
        self.assertIn('n:=U.StrToInt(s);',result)
        self.assertNotIn('MikroStrings.MikroStrToInt',result)


if __name__ == '__main__':
    unittest.main()
