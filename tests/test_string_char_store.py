"""Only narrow local Char functions at proved string element stores."""
import unittest
from compat.frontend import translate


SOURCE = ("program T; var S:string[2]; V:Byte; function Digit(A:Byte):Char; "
          "begin Result:='a' end; begin S[1]:=Digit(V) end.")


class CharStoreTests(unittest.TestCase):
    def translated(self, source):
        return translate(source, 'T.mpas', target='STM32H743VI')[0]

    def test_exact_byte_return_conversion(self):
        for arg in ['V']+['V shr '+str(i) for i in range(8)]:
            with self.subTest(arg=arg):
                result = self.translated(SOURCE.replace('Digit(V)', f'Digit({arg})'))
                self.assertIn(f'S[1]:=System.Byte(Digit({arg}))', result)
                self.assertEqual(result.count('Digit('), 2)

    def test_unproven_calls_are_left_to_backend(self):
        for before, after in [('S[1]', 'S[2]'), ('S[1]', 'S[V]'),
                              ('V:Byte', 'V:Word'), ('A:Byte', 'A:Word'),
                              ('Digit(V)', 'Digit(V shr 8)'),
                              ('Digit(V)', 'Digit(V)+1'),
                              ('Digit(V)', 'Digit(V+1)')]:
            with self.subTest(after=after):
                result = self.translated(SOURCE.replace(before, after))
                self.assertNotIn('System.Byte(Digit(', result)
