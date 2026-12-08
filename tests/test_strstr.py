import unittest
from compat.frontend import CompatibilityError, translate


class StrstrTests(unittest.TestCase):
    def test_known_buffers_and_one_ascii_pattern(self):
        source=("program P; const needle:string[1]='.'; var s:string[6]; n:dword; "
                "begin n:=strstr(s,'.'); n:=strstr(s,needle); end.")
        code,_=translate(source)
        self.assertIn("MikroStrings.MikroStrStr(s,'.')",code)
        self.assertIn('MikroStrings.MikroStrStr(s,needle)',code)

    def test_rejects_unverified_arguments_and_preserves_user_declaration(self):
        for call in ("strstr('abc','a')",'strstr(s,0)',"strstr(s,'a'+'b')",'strstr(s,s,s)',
                     "strstr(s[0],'a')",'U.strstr(s,s)'):
            with self.subTest(call=call),self.assertRaises(CompatibilityError):
                translate(f'program P; var s:string[6]; n:dword; begin n:={call}; end.')
        result,_=translate('program P; uses U; var s:string[6]; n:dword; begin n:=U.strstr(s,s); end.',
                           project_routines={'strstr'})
        self.assertIn('n:=U.strstr(s,s);',result)
        self.assertNotIn('MikroStrings.MikroStrStr',result)


if __name__ == '__main__':
    unittest.main()
