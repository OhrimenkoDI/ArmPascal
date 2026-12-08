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

    def test_nested_member_uses_the_declaring_units_child_type(self):
        types=('unit TypesUnit;type TFrame=record Length:dword;end;'
               'THandle=record FrameInfo:TFrame;end;implementation end.')
        source=("program P;uses TypesUnit;type TFrame=record Other:word;end;"
                "var H:THandle; V:TFrame; S:string[4]; N:dword;"
                "procedure Assign(var Value:THandle);begin Value.FrameInfo.Length:=$12345678;end;"
                "begin with V do begin Other:=1;end;Assign(H);N:=H.FrameInfo.Length;"
                "S:='AB';N:=Length(S);end.")
        code,_=convert(source,types)
        self.assertIn('Value.FrameInfo.Length:=$12345678',code)
        self.assertIn('N:=H.FrameInfo.Length',code)
        self.assertIn('MikroStringLength(S)',code)
        with self.assertRaisesRegex(CompatibilityError,'MP016'):
            convert(source.replace('record Other:word;end','record Length:word;Other:word;end'),
                    types.replace('Length:dword','Unrelated:dword'))

    def test_nested_member_needs_direct_storage_outside_with(self):
        prefix=("program P;type TFrame=record Length:dword;end;THandle=record FrameInfo:TFrame;end;"
                "var H:THandle; Ptr:^THandle; Items:array[0..1]of THandle; N:dword;")
        for action in ('N:=Ptr^.FrameInfo.Length','N:=Items[0].FrameInfo.Length',
                       'N:=Foreign.H.FrameInfo.Length','N:=H.FrameInfo.Length()',
                       'with H do begin N:=H.FrameInfo.Length;end',
                       'with H do N:=0;N:=H.FrameInfo.Length'):
            with self.subTest(action=action),self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate(prefix+'begin '+action+';end.')


if __name__=='__main__':unittest.main()
