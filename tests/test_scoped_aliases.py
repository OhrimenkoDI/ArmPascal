import unittest
from compat.frontend import translate,CompatibilityError,original_location
from test_string_imports import convert

STORE='unit TypesUnit;type Single=Real;SmallInt=integer;procedure F(var X:Single);implementation procedure F(var X:Single);begin X:=X*2;end;end.'


class ScopedAliasTests(unittest.TestCase):
    def test_local_alias_and_source_map(self):
        src='program P;type Single=Real;SmallInt=integer;R=record X:Single;Y:SmallInt;end;\nvar V:R;begin V.X:=Single(2);Missing:=0;end.'
        code,mapping=translate(src,'probe')
        self.assertIn('Single=Real',code)
        self.assertEqual(original_location(mapping,2,code.splitlines()[1].index('Missing')+1),(2,src.splitlines()[1].index('Missing')+1))

    def test_direct_and_implementation_imports(self):
        self.assertIn('Single=Real',translate('program P;const Bytes:array[0..1]of byte=(1,2);type E=(One,Two);Single=Real;begin end.')[0])
        self.assertIn('X:Single',convert('program P;uses TypesUnit;var X:Single;begin F(X);end.',STORE)[0])
        self.assertIn('X:Single',convert('unit U;procedure Run;implementation uses TypesUnit;var X:Single;procedure Run;begin F(X);end;end.',STORE)[0])
        self.assertIn('Single=Real',translate('unit U;procedure Run;implementation type Single=Real;var X:Single;procedure Run;begin X:=2;end;end.')[0])

    def test_invalid_and_shadowed_local_aliases(self):
        cases=[
            'var X:Single;', 'type Single=word;', 'const Single=Real;',
            'type Single=Real;Single=Real;', 'var X:Single;type Single=Real;',
            'procedure F;type Single=Real;var X:Single;begin end;',
            'type Single=Real;procedure F(Single:word);begin end;',
            'type Single=Real;R=record Single:word;end;',
            'type Single=Real;procedure Single;begin end;',
            'type Real=word;Single=Real;',
            'type Single=Real;procedure F(Real:word);begin end;',
            'type Single=Real;E=(Single,Other);',
            'type Single=Real;procedure F;type Single=word;begin end;',
            'type Single=Real;var X:System.Single;',
            'type Single=Real;var X:Double;',
        ]
        for decl in cases:
            with self.subTest(decl=decl),self.assertRaises(CompatibilityError) as caught:
                translate('program P;'+decl+'begin end.','probe')
            self.assertEqual(caught.exception.code,'MP007')

    def test_import_visibility_and_conflicts(self):
        cases=[
            ('program P;var X:Single;begin end.',[STORE]),
            ('program P;uses Bridge;var X:Single;begin end.',[STORE,'unit Bridge;uses TypesUnit;implementation end.']),
            ('program P;uses TypesUnit;var X:TypesUnit.Single;begin end.',[STORE]),
            ('program P;uses TypesUnit;type Single=Real;begin end.',[STORE]),
            ('program P;uses TypesUnit;var X:Single;begin end.',[STORE,STORE]),
            ('program P;uses Missing;type Single=Real;begin end.',[]),
            ('program P;uses TypesUnit;var X:Single;begin end.',['unit TypesUnit;implementation type Single=Real;end.']),
            ('program P;uses TypesUnit,Other;var X:Single;begin end.',[STORE,'unit Other;type Single=Real;implementation end.']),
            ('program P;uses Other;type Single=Real;begin end.',['unit Other;type Real=word;implementation end.']),
            ('unit U;var X:Single;implementation uses TypesUnit;end.',[STORE]),
        ]
        for src,units in cases:
            with self.subTest(src=src),self.assertRaises(CompatibilityError) as caught:convert(src,*units)
            self.assertEqual(caught.exception.code,'MP007')


if __name__=='__main__':unittest.main()
