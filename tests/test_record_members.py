import unittest
from compat.frontend import translate,CompatibilityError,original_location
from test_string_imports import convert


class RecordMemberTests(unittest.TestCase):
    def test_direct_and_var_same_type(self):
        src='program P;type R=record b0,b17:byte;end;var V:R;procedure F(var V:R);begin\nV.b0:=255;V.b17:=V.b0;end;begin F(V);end.'
        code,mapping=translate(src,'probe')
        self.assertIn('V.b0:=255',code)
        self.assertEqual(original_location(mapping,2,1),(2,1))
        for record in ['packed record b0:byte;end','record case byte of 0:(b0:byte);1:(b1:word);end']:
            self.assertIn('V.b0',translate('program P;type R='+record+';var V:R;begin V.b0:=1;end.')[0])

    def test_record_bits_outside_structured_with(self):
        for record in ('record B0,B17:Byte;end', 'packed record B0,B17:Byte;end',
                       'record case Byte of 0:(B0:Byte);1:(B17:Word);end'):
            prefix = ('program P;type R=' + record + ';T=record Tag:byte;end;'
                      'var V:R;Item:T;begin ')
            scoped = 'with Item do begin Tag:=2;end;'
            code, _ = translate(prefix+'V.B0:=1;'+scoped+'V.B17:=V.B0;'+scoped+'end.')
            self.assertIn('V.B0:=1;', code)
            self.assertIn('V.B17:=V.B0;', code)
            for statement in ('with Item do begin V.B0:=2;end;',
                              'with Item do Tag:=2;V.B0:=2;',
                              scoped+'V.B1:=1;', scoped+'Unknown.B0:=2;'):
                with self.subTest(statement=statement), self.assertRaises(CompatibilityError):
                    translate(prefix+statement+'end.')

    def test_import_type_scope(self):
        unit='unit TypesUnit;type R=record b0:byte;end;implementation end.'
        self.assertIn('V.b0',convert('program P;uses TypesUnit;var V:R;begin V.b0:=1;end.',unit)[0])
        self.assertIn('V.b0',convert('unit U;procedure F;implementation uses TypesUnit;var V:R;procedure F;begin V.b0:=1;end;end.',unit)[0])
        for src,units in [
            ('program P;var V:R;begin V.b0:=1;end.',[unit]),
            ('program P;uses TypesUnit;var V:R;begin V.b0:=1;end.',[unit,unit]),
            ('program P;uses TypesUnit,Other;var V:R;begin V.b0:=1;end.',[unit,unit.replace('TypesUnit','Other')]),
            ('program P;uses TypesUnit;var V:R;begin V.b0:=1;end.',[unit.replace('type','implementation type').replace('implementation end','end')]),
            ('program P;uses TypesUnit;var V:R;begin V.b0:=1;end.',[unit.replace('type R=record b0:byte;end;','uses Other;'),unit.replace('TypesUnit','Other')]),
            ('program P;uses TypesUnit,Missing;var V:R;begin V.b0:=1;end.',[unit]),
        ]:
            with self.subTest(src=src),self.assertRaises(CompatibilityError) as caught:convert(src,*units)
            self.assertEqual(caught.exception.code,'MP003')

    def test_register_pointer_unknown_and_shadowing_remain_rejected(self):
        prefix='program P;type R=record b0:byte;end;'
        cases=[
            ('var V:dword;','V.b0:=1'),('','RCC.b0:=1'),
            ('var V:R;','V.b1:=1'),('var Ptr:^R;','Ptr^.b0:=1'),
            ('var V:array[0..1]of R;','V[0].b0:=1'),
            ('var V:R;','V.b0.b1:=1'),('var V:R;','UnitName.V.b0:=1'),
            ('var V:R;procedure F(var V:dword);begin V.b0:=1;end;','F(V)'),
            ('var V:R;procedure F(V:R);begin V.b0:=1;end;','F(V)'),
            ('var V:R;procedure F;type R=dword;var W:R;begin W.b0:=1;end;','F()'),
            ('type R=dword;var V:R;','V.b0:=1'),
            ('procedure F;type L=record b0:byte;end;var V:L;begin V.b0:=1;end;','F()'),
            ('var V:R;procedure F;type E=(V,Other);begin V.b0:=1;end;','F()'),
            ('var V:R;','with V do V.b0:=1'),
        ]
        for declarations,body in cases:
            with self.subTest(declarations=declarations,body=body),self.assertRaises(CompatibilityError):
                translate(prefix+declarations+'begin '+body+';end.','probe')


if __name__=='__main__':unittest.main()
