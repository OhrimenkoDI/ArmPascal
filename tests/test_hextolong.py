import unittest
from compat.frontend import CompatibilityError, translate


class HexToLongTests(unittest.TestCase):
    def test_numeric_result_from_known_buffers(self):
        source=('program P; var s:string[8]; a:array[8] of Char; n:dword; '
                'function Parse(var text:string):dword; begin Result:=HexToLong(text); end; '
                'begin n:=HexToLong(s) + HexToLong(a); end.')
        result,_=translate(source)
        for name in ('text','s','a'):
            self.assertIn(f'MikroStrings.MikroHexToLong({name})',result)

    def test_preserves_named_user_function_and_rejects_unverified_arguments(self):
        for call in ("HexToLong('01234567')",'HexToLong(1)','HexToLong(s,s)','HexToLong(s[0])','U.HexToLong(s)'):
            with self.subTest(call=call),self.assertRaises(CompatibilityError):
                translate(f'program P; var s:string[8]; n:dword; begin n:={call}; end.')
        result,_=translate('program P; uses U; var s:string[8]; n:dword; begin n:=U.HexToLong(s); end.',
                           project_routines={'hextolong'})
        self.assertIn('n:=U.HexToLong(s);',result)
        self.assertNotIn('MikroStrings.MikroHexToLong',result)


if __name__ == '__main__':
    unittest.main()
