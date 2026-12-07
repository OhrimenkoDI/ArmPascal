import unittest
from compat.frontend import translate,CompatibilityError,original_location
from compat.strings import project_symbols


class CharAliasTests(unittest.TestCase):
    def test_bounds_aliases_records_and_cross_unit_metadata(self):
        unit='unit U;const L=1;H=7;type T=array[L..H]of char;Alias=T;R=record text:Alias;end;implementation end.'
        main="program P;uses U;var a:Alias;p:R;begin a:='AB';p.text:=a;n:=byte(p.text[1]);Missing:=0;end."
        routines,strings,aliases,records,chars=project_symbols([unit,main],with_char_types=True)
        self.assertEqual(chars,{'t':(7,1),'alias':(7,1)})
        self.assertEqual(records['r']['text'],('char_array',7,1))
        self.assertIn('T=array[1..8] of System.Byte',translate(unit)[0])
        result,mapping=translate(main,project_records=records,project_char_types=chars)
        self.assertIn('MikroStringCopy(p.text,a)',result)
        self.assertEqual(original_location(mapping,1,result.index('Missing')+1),(1,main.index('Missing')+1))
        for expression in ['n:=a[1]+1','p.text[1]:=n','inc(a[1])']:
            with self.subTest(expression=expression),self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate('program P;uses U;var a:Alias;p:R;begin '+expression+';end.',project_records=records,project_char_types=chars)

    def test_alias_chain_input_order_and_conflicts(self):
        sources=['unit B;uses A;type Alias=T;implementation end.',
                 'unit A;type T=array[2..6]of char;implementation end.']
        first=project_symbols(sources,with_char_types=True)[4]
        self.assertEqual(first,project_symbols(list(reversed(sources)),with_char_types=True)[4])
        self.assertEqual(first['alias'],(5,2))
        conflicting=sources+['unit C;type T=array[3..7]of char;implementation end.']
        chars=project_symbols(conflicting,with_char_types=True)[4]
        self.assertIsNone(chars['t']);self.assertIsNone(chars['alias'])
        with self.assertRaisesRegex(CompatibilityError,'MP016'):
            translate('program P;var a:T;begin end.',project_char_types=chars)
        with self.assertRaisesRegex(CompatibilityError,'MP016'):
            translate('program P;type T=string[7];begin end.',project_char_types={'t':(7,0)})

    def test_bounds_and_unverified_uses_fail(self):
        for suffix in ['var p:^T;', 'const a:T=(1,2,3,4,5,6,7);',
                       'procedure F(a:T);begin end;', 'procedure F(const a:T);begin end;',
                       'function F:T;begin end;', 'var a:array[2]of T;']:
            with self.subTest(suffix=suffix),self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate('program P;type T=array[1..7]of char;'+suffix+'begin end.')
        with self.assertRaisesRegex(CompatibilityError,'MP016'):
            translate('program P;var a:array[2..6]of char;procedure F;var a:array[3..7]of char;begin end;begin end.')
        with self.assertRaisesRegex(CompatibilityError,'MP016'):
            translate('program P;type T=array[0..65534]of char;begin end.')

    def test_var_parameter_and_imported_variable_guard(self):
        source="unit U;type T=array[1..7]of char;var Imported:T;procedure F(var a:T);implementation procedure F(var a:T);begin a:='X';end;end."
        result=translate(source)[0]
        self.assertIn('MikroStringAssignLiteral(a,',result)
        routines,strings,aliases,records,chars=project_symbols([source],with_char_types=True)
        self.assertIn('imported',strings)
        with self.assertRaisesRegex(CompatibilityError,'MP016'):
            translate('program P;uses U;begin Imported:=Imported;end.',project_strings=strings,project_char_types=chars)


if __name__=='__main__':unittest.main()
