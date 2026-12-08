import unittest
from compat.frontend import translate,CompatibilityError
from test_string_imports import convert

class LengthFieldTests(unittest.TestCase):
    def test_direct_and_var_fields(self):
        source='program P;type R=record Length:word;end;var V:R;procedure F(var V:R);begin V.Length:=V.Length+1;end;begin V.Length:=8;F(V);end.'
        code,_=translate(source)
        self.assertIn('Length:word',code);self.assertIn('V.Length:=8',code)
        self.assertNotIn('MikroStringLength',code)

    def test_packed_and_variant(self):
        for definition in ('packed record Pad:byte;Length:word;end',
                           'record case byte of 0:(Length:word);1:(Other:word);end',
                           'record case Length:byte of 0:(Other:word);end'):
            code,_=translate('program P;type R='+definition+';var V:R;begin V.Length:=0;end.')
            self.assertIn('V.Length:=0',code)

    def test_real_length_remains_a_string_operation(self):
        source="program P;type R=record Length:word;end;var V:R;S:string[8];N:word;begin S:='abc';N:=Length(S);V.Length:=N;end."
        code,_=translate(source)
        self.assertIn('MikroStringLength(S)',code)
        self.assertIn('V.Length:=N',code)

    def test_imported_type(self):
        unit='unit TypesUnit;type R=record Length:word;end;implementation end.'
        code,_=convert('program P;uses TypesUnit;var V:R;begin V.Length:=8;end.',unit)
        self.assertIn('V.Length:=8',code)
        for source,units in [
          ('program P;var V:R;begin V.Length:=8;end.',[unit]),
          ('program P;uses TypesUnit,Other;var V:R;begin V.Length:=8;end.',[unit,unit.replace('TypesUnit','Other')]),
          ('program P;uses TypesUnit;var V:R;begin V.Length:=8;end.',[unit.replace('type','implementation type').replace('implementation end','end')])]:
            with self.assertRaises(CompatibilityError):convert(source,*units)

    def test_unresolved_and_shadowed_remain_rejected(self):
        prefix='program P;type R=record Length:word;end;'
        for decl,body in [
          ('var V:word;','V.Length:=1'),('var P:^R;','P^.Length:=1'),
          ('var V:array[0..1]of R;','V[0].Length:=1'),
          ('var V:R;','with V do V.Length:=1'),
          ('var V:R;procedure F(var V:word);begin V.Length:=1;end;','F(V)'),
          ('var V:R;procedure F(V:R);begin V.Length:=1;end;','F(V)'),
          ('var V:R;','UnitName.V.Length:=1'),
          ('procedure F;type Local=record Length:word;end;var V:Local;begin V.Length:=1;end;','F()'),
          ('var Length:word;','Length:=1'),
        ]:
            with self.subTest(decl=decl,body=body),self.assertRaises(CompatibilityError):
                translate(prefix+decl+'begin '+body+';end.')
        with self.assertRaises(CompatibilityError):translate("program P;var S:string[8];N:word;begin N:=System.Length(S);end.")

if __name__=='__main__':unittest.main()
