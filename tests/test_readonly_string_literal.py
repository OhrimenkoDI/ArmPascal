import unittest
from compat.frontend import CompatibilityError, translate


class ReadOnlyStringLiteralTests(unittest.TestCase):
    def test_literal_before_a_value_and_record_var(self):
        source = ("program P; type TPair=record Count:DWord; end; "
                  "var Text:string[8]; P:Tpair; "
                  "procedure Save(var Name:string; Value:Real); "
                  "begin Text:=Name; end; "
                  "procedure SavePair(var Prefix:string; var Value:TPair); "
                  "begin Text:=Prefix+'.N'; end; "
                  "begin Save('L',0.25); SavePair('R',P); end.")
        code = translate(source)[0]
        self.assertIn('Literal: System.ShortString; Value: System.Single',code)
        self.assertIn('Literal: System.ShortString; var Value: tpair',code)
        self.assertIn("('L',0.25)",code)
        self.assertIn("('R',P)",code)
        for old,new in (('Text:=Name','Text:=Name; Name[0]:=0'),
                        ('Text:=Name','Text:=Name; Escape(@Name)'),
                        ("SavePair('R',P)","SavePair('12345678',P)")):
            with self.subTest(new=new),self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate(source.replace(old,new))
