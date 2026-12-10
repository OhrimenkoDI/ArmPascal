import unittest
from compat.frontend import translate,CompatibilityError,original_location


class ScalarCharTests(unittest.TestCase):
    def test_storage_and_typed_uses(self):
        source="program P; var c:char;s:string[8];begin c:=ReadChar();if(c=#13)or('A'=c)then s[0]:=c;c:='Z';n:=byte(c);n:=SizeOf(c);Missing:=0;end."
        result,mapping=translate(source)
        self.assertIn('c:char',result)
        self.assertIn('c:=ReadChar()',result)
        for value in [13,65,90]:self.assertIn(f'System.AnsiChar({value})',result)
        self.assertIn('s[0]:=System.Byte(c)',result)
        self.assertEqual(original_location(mapping,1,result.index('Missing')+1),(1,source.index('Missing')+1))
        result=translate("program P;var a,b:char;begin a:='A';b:=a;if a=b then n:=1;end.")[0]
        self.assertIn('b:=a',result)

    def test_unsafe_uses_are_rejected(self):
        for statement in ['c:=c+1','n:=SizeOf(c+1)','inc(c)','n:=c+1','n:=@c','F(c)',
                          "c:='AB'","c:='''';",'c:=255','if c>127 then n:=1','other[0]:=c']:
            with self.subTest(statement=statement),self.assertRaisesRegex(CompatibilityError,'MP017'):
                translate('program P;var c:char;begin '+statement+';end.')
        with self.assertRaisesRegex(CompatibilityError,'ambiguous'):
            translate("program P;var c:char;procedure F;var c:byte;begin end;begin c:='A';end.")

    def test_record_character_store_checks_the_terminal_type_and_scope(self):
        record = ('program P;type Leaf=record C:char;end;'
                  'R=record Inner:Leaf;end;var Value:R;begin ')
        code, _ = translate(record + "Value.Inner.C:='A';end.")
        self.assertIn('Value.Inner.C:=System.AnsiChar(65)', code)
        for source in (
            record + "Value.Inner.C:='AB';end.",
            record.replace('C:char','C:byte') + "Value.Inner.C:='A';end.",
            record.replace('type Leaf','type Char=Byte;Leaf') + "Value.Inner.C:='A';end.",
        ):
            with self.subTest(source=source), self.assertRaisesRegex(CompatibilityError, 'MP001'):
                translate(source)



if __name__=='__main__':unittest.main()
