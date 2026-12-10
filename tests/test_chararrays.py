import unittest
from compat.frontend import translate,CompatibilityError,original_location
from compat.strings import project_symbols


class DirectCharBufferTests(unittest.TestCase):
    def test_storage_and_string_operations(self):
        source="program P; const N=7; var a:array[N]of char; s:string[8]; begin a[0]:=255; n:=byte(a[0]); a:='AB'; s:=a+a; MissingName:=0; end."
        result,mapping=translate(source)
        self.assertIn('a:array[0..7] of System.Byte',result)
        self.assertIn('MikroStringAssignLiteral(a,',result)
        self.assertIn('__APCConcatSource(a)',result)
        self.assertEqual(original_location(mapping,1,result.index('MissingName')+1),(1,source.index('MissingName')+1))

    def test_scalar_semantics_and_compound_storage_are_guarded(self):
        for statement in ['n:=a[0];','n:=a[0]+1;','n:=SizeOf(a[0]+1);','a[0]:=256;','a[0]:=n;','Inc(a[0]);','n:=byte(a[0+1]);']:
            with self.subTest(statement=statement),self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate('program P; var a:array[7]of char; begin '+statement+' end.')
        for declaration in ['var a:array[6..2]of char;','type T=array[7]of char;var p:^T;','var a:record text:array[7]of char;end;',
                            'var a:array[2]of array[7]of char;','var a:array[0]of char;',
                            'procedure F(var a:array[7]of char);begin end;']:
            with self.subTest(declaration=declaration),self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate('program P; '+declaration+' begin end.')

    def test_comparison_and_element_copy_share_the_byte_representation(self):
        prefix = 'program P;var A,B:array[1..7] of Char;I:Byte;begin '
        source = prefix + "if (A[I]<>#0) and ('B'<=A[I]) then B[I]:=A[I];end."
        code, _ = translate(source)
        self.assertIn('A[I]<>System.Byte(0)', code)
        self.assertIn('System.Byte(66)<=A[I]', code)
        self.assertIn('B[I]:=A[I]', code)
        for statement in ("if A[I]='AB' then B[I]:=0", "B[I]:=A[I]+1", "if A[10]=#0 then B[I]:=0"):
            with self.subTest(statement=statement), self.assertRaisesRegex(CompatibilityError, 'MP016'):
                translate(prefix+statement+';end.')

    def test_imported_buffers_and_name_conflicts(self):
        routines,strings=project_symbols(['unit U; var a:array[7]of char; implementation end.'])
        self.assertIn('a',strings)
        with self.assertRaisesRegex(CompatibilityError,'MP016'):
            translate('program P; uses U; begin U.a:=U.a; end.',project_strings=strings)
        with self.assertRaisesRegex(CompatibilityError,'MP016'):
            translate('program P; var a:array[7]of char; procedure F; var a:string[7]; begin end; begin end.')

    def test_conversion_calls_require_string_destinations(self):
        source='program P; var s:string[7]; begin WordToStr(GetValue(),s); Ltrim(s); end.'
        result=translate(source)[0]
        self.assertIn('MikroWordToStr(GetValue(),s)',result)
        self.assertIn('MikroLtrim(s)',result)
        for source in [
            'program P; var s:string[4]; begin WordToStr(42,s); end.',
            'program P; var a:array[0..7]of byte; begin WordToStr(42,a); end.',
            'program P; var a:array[0..7]of byte; begin Ltrim(a); end.',
            'program P; var s:string[8]; begin Ltrim(s,s); end.',
            'program P; var s:string[8]; begin WordToStr(1,2,s); end.',
            'program P; var s:string[8]; begin WordToStr(1,s[0]); end.',
        ]:
            with self.subTest(source=source),self.assertRaisesRegex(CompatibilityError,'MP016'):translate(source)


    def test_rtrim_accepts_mutable_string_storage(self):
        source=('program P; var s:string[8]; a:array[8] of Char; '
                'procedure TrimArg(var text:string); begin RTrim(text); end; '
                'begin RTrim(s); RTrim(a); TrimArg(s); end.')
        result,_=translate(source)
        for name in ('text','s','a'):
            self.assertIn(f'MikroStrings.MikroRtrim({name})',result)

    def test_rtrim_rejects_unverified_arguments_and_preserves_user_routine(self):
        for statement in ('RTrim(1);','RTrim(s,s);','RTrim(s[0]);','U.RTrim(s);'):
            with self.subTest(statement=statement),self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate('program P; var s:string[8]; begin '+statement+' end.')
        with self.assertRaisesRegex(CompatibilityError,'MP016'):
            translate("program P; const text:string[8]='x'; begin RTrim(text); end.")
        source=('program P; var s:string[8]; '
                'procedure RTrim(var text:string); begin text[0]:=0; end; '
                'begin RTrim(s); end.')
        result,_=translate(source)
        self.assertIn('begin RTrim(s); end.',result)
        self.assertNotIn('MikroStrings.MikroRtrim',result)


if __name__=='__main__':unittest.main()
