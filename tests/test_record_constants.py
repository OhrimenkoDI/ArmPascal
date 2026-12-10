import unittest
from compat.frontend import translate,CompatibilityError,compiler_location
from compat.string_project import StringProject

class RecordConstantTests(unittest.TestCase):
    def test_grouped_fields_scalar_ranges_and_names(self):
        source='program P;const Vendor:word=$2DBC;type T=record A,B:byte;W:word;D:dword;I:integer;L:longint;end;const C:T=(1,255,Vendor,$FFFFFFFF,-32768,-2147483648);begin end.'
        code,_=translate(source)
        self.assertIn('(A:1;B:255;W:11708;D:4294967295;I:-32768;L:-2147483648)',code)
        self.assertIn('{$J-}',code)
    def test_char_fields_arrays_and_nested_record(self):
        source="program P;const C:char=128;type Inner=record Ch:char;Raw:array[2]of char;end;Outer=packed record N:byte;R:Inner;Words:array[3..4]of word;end;const A:Outer=(7,('A',(0,255)),('O',#255));begin end."
        code,_=translate(source)
        self.assertIn('C:char=System.AnsiChar(128)',code)
        self.assertIn('(N:7;R:(Ch:System.AnsiChar(65);Raw:(0,255,0));Words:(79,255))',code)
        self.assertIn('Raw:array[0..2] of System.Byte',code)
    def test_initializer_counts(self):
        prefix='program P;type T=record A:byte;W:array[2]of word;end;const C:T='
        for value in ('(1)','(1,(2))','(1,(2,3,4))','(1,(2,3),4)','(1,(2,3),)','(1,(2,))'):
            with self.subTest(value=value),self.assertRaisesRegex(CompatibilityError,'MP025'):translate(prefix+value+';begin end.')
    def test_range_and_expression_rejections(self):
        for kind,value in [('byte','256'),('char','-1'),('word','65536'),('dword','4294967296'),('integer','32768'),('longint','-2147483649'),('word','1+2'),('byte',"'AB'"),('word',"'я'")]:
            with self.subTest(kind=kind,value=value),self.assertRaisesRegex(CompatibilityError,'MP025'):
                translate('program P;type T=record A:'+kind+';end;const C:T=('+value+');begin end.')
    def test_local_and_ambiguous_scopes_rejected(self):
        for source in [
            'program P;type T=record A:byte;end;procedure F;const C:T=(1);begin end;begin end.',
            'program P;type T=record A:byte;end;const C:T=(1);procedure F(T:byte);begin end;begin end.',
            'program P;type Byte=word;T=record A:byte;end;const C:T=(1);begin end.',
            'program P;type E=(Byte,Other);T=record A:byte;end;const C:T=(1);begin end.',
            'program P;const V=1;type T=record A:byte;end;const C:T=(V);procedure F(V:word);begin end;begin end.',
            'program P;type T=record A:byte;end;const C:T=(Later);Later=1;begin end.',
            'program P;uses Unknown;type T=record A:byte;end;const C:T=(1);begin end.',
        ]:
            with self.subTest(source=source),self.assertRaisesRegex(CompatibilityError,'MP025'):translate(source)
    def test_unsupported_layouts_and_union_rejected(self):
        for fields,values in [('case byte of 0:(A:byte);1:(B:word);','(1)'),('A:real;','(1.0+2.0)'),('A:string[2];',"('ab')"),('A:^byte;','(0)'),('A:array[2]of short;','((0,1))')]:
            with self.subTest(fields=fields),self.assertRaisesRegex(CompatibilityError,'MP025'):
                translate('program P;type T=record '+fields+'end;const C:T='+values+';begin end.')
    def test_original_error_and_generated_source_mapping(self):
        source='program P;\ntype T=record A:word;end;\nconst C:T=(0x1234);\nbegin Missing:=0;end.'
        code,m=translate(source);p=code.index('Missing');prefix=code[:p]
        self.assertEqual(compiler_location(m,prefix.count('\n')+1,len(prefix.rsplit('\n',1)[-1])+1),(4,7))
        with self.assertRaises(CompatibilityError) as err:translate(source.replace('0x1234','65536'))
        self.assertEqual((err.exception.code,err.exception.line,err.exception.column),('MP025',3,12))
    def test_flat_imported_record_accepts_real_literals(self):
        unit = 'unit U;type T=record A:byte;R:real;end;implementation end.'
        source = 'program P;uses U;const C:T=(1,-0.707106781);begin end.'
        project = StringProject([unit, source], ['U.mpas', 'P.mpas'])
        code, _ = translate(source, project_string_storage=project)
        self.assertIn('C:T=(A:1;R:-0.707106781)', code)

    def test_imported_record_requires_unique_visible_scalar_fields(self):
        source = 'program P;uses U,V;const C:T=(1);begin end.'
        for unit, other in [
            ('unit U;type T=record A:byte;end;implementation end.',
             'unit V;type T=word;implementation end.'),
            ('unit U;type T=record A:array[1] of byte;end;implementation end.',
             'unit V;implementation end.'),
            ('unit U;type Real=word;T=record A:real;end;implementation end.',
             'unit V;implementation end.'),
        ]:
            with self.subTest(unit=unit, other=other):
                project = StringProject([unit, other, source], ['U.mpas', 'V.mpas', 'P.mpas'])
                with self.assertRaisesRegex(CompatibilityError, 'MP025'):
                    translate(source, project_string_storage=project)

    def test_char_constants_fail_without_encoding_guess(self):
        for value in ('256',"'AA'",'1+1','-1'):
            with self.subTest(value=value),self.assertRaisesRegex(CompatibilityError,'MP025'):
                translate('program P;const C:char='+value+';begin end.')
        self.assertIn('System.AnsiChar(0)',translate('program P;const C:char=#0;begin end.')[0])
    def test_unrelated_or_shadowed_imported_record_does_not_reclassify_scalar(self):
        other='unit U;type T=record A:byte;end;implementation end.'
        for uses in ('','uses U;'):
            source='program P;'+uses+'type T=word;const C:T=1;begin end.'
            project=StringProject([other,source],['U.mpas','P.mpas'])
            code,_=translate(source,project_string_storage=project)
            self.assertIn('const C:T=1',code)

if __name__=='__main__':unittest.main()
