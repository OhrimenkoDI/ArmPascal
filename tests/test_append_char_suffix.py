"""String append lowering must preserve the prefix and call the function once."""
import unittest

from compat.frontend import CompatibilityError, translate


class AppendCharSuffixTest(unittest.TestCase):
    SAMPLE = """program P;
function Digit(N:Byte):Char;
begin Result:='F'; end;
procedure Render(Index:Byte);
var Txt:string[8];
begin Txt:='P'; Txt:=Txt+Digit(Index)+' '; end;
begin Render(4); end."""

    def test_snapshot_and_suffix(self):
        code = translate(self.SAMPLE)[0]
        self.assertEqual(code.count('Digit(Index)'), 1)
        self.assertEqual(code.count('MikroStrings.MikroStringCopy('), 2)
        self.assertIn('System.Byte(Digit(Index)),#32,True)', code)

    def test_unproven_call(self):
        for expr in ('Digit(Index+1)', 'Digit(Index)+Digit(Index)', 'Unknown(Index)'):
            with self.subTest(expr=expr), self.assertRaisesRegex(CompatibilityError, 'MP016'):
                translate(self.SAMPLE.replace('Digit(Index)', expr))

    def test_capacity(self):
        with self.assertRaisesRegex(CompatibilityError, 'exceed destination capacity'):
            translate(self.SAMPLE.replace('string[8]', 'string[1]'))

    def test_byte_sum(self):
        source = self.SAMPLE.replace("Digit(Index)+' '", "' 0 '+Char(48+Index)+#13+#10")
        self.assertIn('System.Byte(48+Index),#13#10,True)', translate(source)[0])
        for before, after in [('Index:Byte', 'Index:Word'), ('48+', '256+'), ('48+', '48-')]:
            with self.subTest(after=after), self.assertRaisesRegex(CompatibilityError, 'MP016'):
                translate(source.replace(before, after))
