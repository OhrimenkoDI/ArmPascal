import unittest
from compat.frontend import translate,CompatibilityError,original_location
from test_string_imports import convert


class ByteConstantTests(unittest.TestCase):
    def test_exact_bytes_comments_and_maps(self):
        src="program P;const Cap=4;Packet:array[2..Cap+1]of byte=('A', {keep} #0,0xFF,',');\nbegin Missing:=Packet[2];end."
        code,mapping=translate(src,'probe')
        for value in (65,0,44):self.assertIn('System.Byte('+str(value)+')',code)
        self.assertIn('{keep}',code);self.assertIn('$FF',code)
        line=next(i for i,s in enumerate(code.splitlines(),1) if 'Missing' in s)
        self.assertEqual(original_location(mapping,line,code.splitlines()[line-1].index('Missing')+1),(2,7))

    def test_unit_public_private_and_known_imports(self):
        for src in ["unit U;const B:array[0..0]of byte=('A');implementation end.",
                    "unit U;procedure Run;implementation const B:array[0..0]of byte=('A');procedure Run;begin end;end."]:
            self.assertIn('System.Byte(65)',translate(src,'probe')[0])
        self.assertIn('System.Byte(65)',convert("program P;uses Store;const B:array[0..0]of byte=('A');begin end.",'unit Store;var X:word;implementation end.')[0])

    def test_invalid_values_counts_and_unverified_forms(self):
        for declaration in [
            "B:array[0..1]of byte=('A');", "B:array[0..0]of byte=('A','B');",
            "B:array[0..0]of byte=('AB');", "B:array[0..0]of byte=('');",
            "B:array[0..0]of byte=('я');", "B:array[0..0]of byte=('''');",
            "B:array[0..0]of byte=(#256);", "B:array[0..0]of byte=(#01);",
            "B:array[0..0]of byte=(#$41);", "B:array[0..0]of byte=('A'+1);",
            "B:array[0..0]of byte=('A',);", "B:array[0..1]of byte=('A',256);",
            "B:array[-1..-1]of byte=('A');",
            "B:array[0..0]of word=('A');", "B:array[0..0]of byte=(('A'));",
        ]:
            with self.subTest(declaration=declaration),self.assertRaises(CompatibilityError):
                translate('program P;const '+declaration+'begin end.','probe')
        for source in [
            "program P;procedure Run;var B:array[0..0]of byte=('A');begin end;begin end.",
            "program P;var B:array[0..0]of byte=('A');begin end.",
            "program P;type Byte=word;const B:array[0..0]of byte=('A');begin end.",
            "program P;uses Unknown;const B:array[0..0]of byte=('A');begin end.",
        ]:
            with self.subTest(source=source),self.assertRaises(CompatibilityError):translate(source,'probe')
        with self.assertRaises(CompatibilityError):
            convert("program P;uses Store;const B:array[0..0]of byte=('A');begin end.",'unit Store;type Byte=word;implementation end.')


    def test_routine_local_byte_constant_has_its_own_scope(self):
        src = ("program P; function Lookup(I: Byte): Byte; "
               "const Codes: array[2..3] of Byte = ('T', {keep} #224); "
               "begin Result := Codes[I]; end; begin end.")
        code = translate(src)[0]
        self.assertIn("(System.Byte(84), {keep} System.Byte(224))", code)
        for changed in (
            src.replace('function Lookup', 'type Byte = Word; function Lookup'),
            src.replace('const Codes', 'var Codes'),
            src.replace("'T', {keep} #224", "'T', {keep} #256"),
            src.replace('[2..3]', '[2..4]'),
        ):
            with self.subTest(changed=changed), self.assertRaisesRegex(CompatibilityError,'MP001'):
                translate(changed)


    def test_scalar_and_var_array_byte_stores_inside_case(self):
        src = ("program P; type TBuffer=array[1..4] of Byte; "
               "procedure Put(var B:TBuffer; I:Word); var N:Byte; "
               "begin case I of 1: N:='T'; 2: N:='0'+Byte((I div 2) mod 10); "
               "else N:=#224; end; case I of 1: B[I]:='L'; "
               "2: B[I]:='0'+Byte(I div 2); else B[I]:=N end; end; begin end.")
        code = translate(src)[0]
        self.assertIn("1: N:=System.Byte(84);", code)
        self.assertIn("N:=System.Byte(48)+Byte((I div 2) mod 10)", code)
        self.assertIn("N:=System.Byte(224)", code)
        self.assertIn("1: B[I]:=System.Byte(76);", code)
        self.assertIn("B[I]:=System.Byte(48)+Byte(I div 2)", code)
        for changed in (
            src.replace('var N:Byte;', 'var N:Word;'),
            src.replace('of Byte;', 'of Word;'),
            src.replace("N:='T'", "N:='T'+1"),
            src.replace("B[I]:='L'", "B[I]:='L'+Byte(I,I)"),
        ):
            with self.subTest(changed=changed), self.assertRaisesRegex(CompatibilityError,'MP001'):
                translate(changed)


    def test_literals_written_to_local_and_module_named_byte_arrays(self):
        source = ("program P; const Size=8; type TPayload=array[3..Size+2] of Byte; "
                  "var Packet:TPayload; procedure Put; var Local:TPayload; "
                  "begin Local[3]:='B'; Packet[4]:=#255; end; begin Put; end.")
        code = translate(source)[0]
        self.assertIn('Local[3]:=System.Byte(66)', code)
        self.assertIn('Packet[4]:=System.Byte(255)', code)
        for old, new in (('of Byte;', 'of Word;'), ('Local[3]', 'Local[2]'),
                         ('Packet[4]', 'Packet[11]'), ('Packet:TPayload;', 'Packet:TPayload; absolute $20000000;')):
            with self.subTest(new=new),self.assertRaisesRegex(CompatibilityError,'MP001|MP006'):
                translate(source.replace(old,new))

    def test_byte_comparisons_use_the_unsigned_literal_code(self):
        src = ("program P; function Check(N:Byte):Boolean; "
               "begin Result := (N>='A') and (N<=#224) and (N<>#128); end; begin end.")
        code = translate(src)[0]
        self.assertIn("N>=System.Byte(65)", code)
        self.assertIn("N<=System.Byte(224)", code)
        self.assertIn("N<>System.Byte(128)", code)
        for changed in (
            src.replace('N:Byte', 'N:Word'),
            src.replace("N>='A'", "N>='A'+1"),
            src.replace('N<>#128', 'N<>#256'),
            src.replace('program P;', 'program P; type Byte = Word;'),
        ):
            with self.subTest(changed=changed), self.assertRaisesRegex(CompatibilityError,'MP001'):
                translate(changed)


    def test_literal_assignment_to_an_inline_byte_array_field(self):
        src = ("program P; type THeader=record Bytes:array[2..5] of Byte; end; "
               "var Header:THeader; begin Header.Bytes[2]:='A'; Header.Bytes[5]:=#255; end.")
        code = translate(src)[0]
        self.assertIn('Header.Bytes[2]:=System.Byte(65)',code)
        self.assertIn('Header.Bytes[5]:=System.Byte(255)',code)
        for changed in (
            src.replace('Header.Bytes[2]', 'Header.Bytes[1]'),
            src.replace('array[2..5] of Byte', 'array[2..5] of Word'),
            src.replace("Bytes[2]:='A'", "Bytes[2]:='A'+1"),
            src.replace('THeader=record','THeader=packed record'),
        ):
            with self.subTest(changed=changed), self.assertRaisesRegex(CompatibilityError,'MP001'):
                translate(changed)


    def test_literal_stores_in_inline_local_byte_arrays_follow_routine_scope(self):
        source = ("program P; var Packet:array[2..6] of Word; "
                  "procedure Prepare; var Packet:array[2..6] of Byte; "
                  "begin Packet[2]:='I'; Packet[6]:=#255; end; "
                  "procedure Other; var Packet:array[1..3] of Byte; "
                  "begin Packet[1]:='D'; end; begin Prepare; Other; end.")
        code = translate(source)[0]
        self.assertIn('Packet[2]:=System.Byte(73)',code)
        self.assertIn('Packet[6]:=System.Byte(255)',code)
        self.assertIn('Packet[1]:=System.Byte(68)',code)
        for old,new in (('Packet[2]', 'Packet[1]'), ('[2..6] of Byte', '[2..6] of Word'),
                        ('begin Prepare; Other;', "begin Packet[2]:='I'; Other;")):
            with self.subTest(new=new),self.assertRaisesRegex(CompatibilityError,'MP001'):
                translate(source.replace(old,new))

    def test_literal_store_in_a_byte_array_bounded_by_sizeof_and_constants(self):
        src = ("program P; uses Store; const Header=12; Trailer=4; "
               "var Frame: array[0..SizeOf(THeader)+Header+Trailer-1] of Byte; "
               "begin Frame[0]:='M'; Frame[3]:=#255; end.")
        owner = ('unit Store; type THeader=record Tag:DWord; Flag:Byte; end; '
                 'implementation end.')
        code = convert(src,owner)[0]
        self.assertIn('SizeOf(THeader)+Header+Trailer-1',code)
        self.assertIn('Frame[0]:=System.Byte(77)',code)
        self.assertIn('Frame[3]:=System.Byte(255)',code)
        for changed, provider in (
            (src.replace('Frame[3]', 'Frame[16]'),owner),
            (src.replace('Header+Trailer-1','Header-Trailer-9'),owner),
            (src.replace('SizeOf(THeader)','SizeOf(THeader,Header)'),owner),
            (src,owner.replace('implementation','function SizeOf(N:Word):Word; implementation')),
            (src.replace('begin Frame', 'var SizeOf:Word; begin Frame'), owner),
        ):
            with self.subTest(changed=changed,provider=provider),self.assertRaisesRegex(CompatibilityError,'MP001'):
                convert(changed,provider)

    def test_comparison_in_an_inline_byte_array_of_an_imported_record(self):
        owner = ('unit Store; type THeader=record Bytes:array[2..5] of Byte; end; '
                 'implementation end.')
        source = ("program P; uses Store; function Check(var Header:THeader; I:Byte):Boolean; "
                  "begin Result := (Header.Bytes[I]<>' ') and (Header.Bytes[5]=#255); "
                  "end; begin end.")
        code = convert(source,owner)[0]
        self.assertIn('Header.Bytes[I]<>System.Byte(32)',code)
        self.assertIn('Header.Bytes[5]=System.Byte(255)',code)
        for changed, provider in (
            (source,owner.replace('of Byte','of Word')),
            (source,owner.replace('=record','=packed record')),
            (source,owner.replace('type THeader','type Byte=Word; THeader')),
            (source.replace('I:Byte','I:Word'),owner),
            (source.replace('Bytes[5]','Bytes[6]'),owner),
            (source.replace('Bytes[I]','Bytes[I+1]'),owner),
            (source.replace("<>' '","<>' '+1"),owner),
        ):
            with self.subTest(changed=changed,provider=provider),self.assertRaisesRegex(CompatibilityError,'MP001'):
                convert(changed,provider)

    def test_literal_assignment_with_a_public_constant_bound(self):
        owner = 'unit Bounds; procedure Dummy; const Count=6; implementation procedure Dummy; begin end; end.'
        src = "program P; uses Bounds; var Packet:array[0..Count-1] of Byte; begin Packet[0]:='W'; end."
        self.assertIn('Packet[0]:=System.Byte(87)',convert(src,owner)[0])
        for changed, provider in (
            (src.replace('Packet[0]', 'Packet[6]'),owner),
            (src.replace('Packet[0]', 'Packet[1+1]'),owner),
            (src.replace("Packet[0]:='W'", "Packet[0]:='W'+1"),owner),
            (src,owner.replace('const Count=6; implementation','implementation const Count=6;')),
        ):
            with self.subTest(changed=changed,provider=provider),self.assertRaisesRegex(CompatibilityError,'MP001'):
                convert(changed,provider)


    def test_literal_store_in_a_verified_dtcm_byte_view(self):
        from compat.string_project import StringProject

        owner = ('unit uMainVar; var HeadMainVar: array[0..1500-1] of Byte; absolute 0x2000F000-4; '
                 'HeadMainVar32: array[0..375-1] of DWord; absolute 0x2000F000-4; implementation end.')
        source = ("program P; uses uMainVar; var Index: Word; begin "
                  "HeadMainVar[Index+8] := #13; HeadMainVar[1499] := 'Z'; end.")

        def compile_source(text, *, profile=True, extra=None):
            sources, paths = [text, owner], ['main', 'owner']
            if extra:
                sources.append(extra)
                paths.append('other')
            project = StringProject(sources, paths)
            fixed = ('owner','aero15t','auto') if profile else None
            return translate(text, paths[0], target='STM32F767ZI', project_string_storage=project,
                             fixed_bit_record=fixed)[0]

        code = compile_source(source)
        self.assertIn('HeadMainVar[System.Word(Index+8)] := System.Byte(13)', code)
        self.assertIn('HeadMainVar[1499] := System.Byte(90)', code)
        for text,options in (
            (source,{}),
            (source.replace('Index: Word', 'Index: Integer'),{'profile':True}),
            (source.replace('Index+8', 'Index+65536'),{'profile':True}),
            (source.replace('1499', '1500'),{'profile':True}),
            (source.replace('uses uMainVar;', 'uses uMainVar, Other;'),
             {'profile':True,'extra':'unit Other; var HeadMainVar: array[0..1499] of Byte; implementation end.'}),
        ):
            with self.subTest(text=text,options=options), self.assertRaisesRegex(CompatibilityError,'MP001'):
                compile_source(text,profile=options.get('profile',False),extra=options.get('extra'))

    def test_literal_comparison_reads_a_public_byte_array(self):
        owner = 'unit Frame; var Payload:array[0..12-1] of Byte; implementation end.'
        src = "program P; uses Frame; var Match:Boolean; begin Match:=False; if (Payload[0]='P') then Match:=True; end."
        self.assertIn('Payload[0]=System.Byte(80)',convert(src,owner)[0])
        for changed, provider in (
            (src.replace('Payload[0]', 'Payload[12]'),owner),
            (src.replace('Payload[0]', 'Payload[1+1]'),owner),
            (src,owner.replace(' of Byte',' of Word')),
            (src,owner.replace('var Payload','implementation var Payload').replace('; implementation end.','; end.')),
        ):
            with self.subTest(changed=changed,provider=provider),self.assertRaisesRegex(CompatibilityError,'MP001'):
                convert(changed,provider)


if __name__=='__main__':unittest.main()
