import unittest
from compat.frontend import CompatibilityError, translate


class StrCmpTests(unittest.TestCase):
    def test_reads_known_buffers_and_string_constants(self):
        source=("program P; const needle:string[1]='B'; var s:string[6]; n:integer; "
                'function Compare(var first, second:string):integer; begin Result:=StrCmp(first,second); end; '
                'begin n:=StrCmp(s,needle); end.')
        code,_=translate(source)
        self.assertIn('MikroStrings.MikroStrCmp(s,needle)',code)
        self.assertIn('MikroStrings.MikroStrCmp(first,second)',code)

    def test_reads_ascii_literal_on_either_side(self):
        source = ("program P; var s:string[6]; n:integer; "
                  "begin n:=StrCmp(s,'A'); n:=StrCmp('',s); end.")
        code, _ = translate(source)
        self.assertIn("MikroStrings.MikroStrCmp(s,'A')", code)
        self.assertIn("MikroStrings.MikroStrCmp('',s)", code)

    def test_rejects_unverified_arguments_and_preserves_user_declaration(self):
        for call in ("StrCmp('A','B')", "StrCmp(s,'A'+'B')", "StrCmp(s,'é')",
                     'StrCmp(s,0)', 'StrCmp(s,s,s)', 'StrCmp(s[0],s)', 'U.StrCmp(s,s)'):
            with self.subTest(call=call),self.assertRaises(CompatibilityError):
                translate(f'program P; var s:string[6]; n:integer; begin n:={call}; end.')
        result,_=translate('program P; uses U; var s:string[6]; n:integer; begin n:=U.StrCmp(s,s); end.',
                           project_routines={'strcmp'})
        self.assertIn('n:=U.StrCmp(s,s);',result)
        self.assertNotIn('MikroStrings.MikroStrCmp',result)


if __name__ == '__main__':
    unittest.main()
