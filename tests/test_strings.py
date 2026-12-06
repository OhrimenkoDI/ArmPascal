import unittest
from compat.frontend import translate, CompatibilityError, original_location
from compat.strings import project_symbols


class StringFrontendTests(unittest.TestCase):
    def test_unrelated_records_do_not_block_string_storage(self):
        source = ("program P; type T=record n:word; nested:record x:byte; end; end; "
                  "var r:T; s:string[8]; begin r.n:=7; s:='ABC'; n:=Length(s); end.")
        generated, _ = translate(source)
        self.assertIn('nested:record x:byte; end', generated)
        self.assertIn("MikroStringAssignLiteral(s,'ABC')", generated)
        self.assertIn('MikroStringLength(s)', generated)

    def test_record_fields_and_ambiguous_names_still_fail(self):
        sources = [
            'program P; var r:record s:string[8]; end; begin end.',
            'program P; type T=record r:record s:string[8]; end; end; begin end.',
            'program P; type T=record s:word; end; var s:string[8]; begin end.',
            'program P; type T=record r:record x:word; end; var s:string[8]; begin end.',
            'program P; type T=object n:word; end; var s:string[8]; begin end.',
            'program P; type T=record procedure F; end; var s:string[8]; begin end.',
        ]
        for source in sources:
            with self.subTest(source=source), self.assertRaisesRegex(CompatibilityError, 'MP016'):
                translate(source)

    def test_project_scan_keeps_original_error_path(self):
        with self.assertRaisesRegex(CompatibilityError, r'old.mpas\(1,1\).*LEX002'):
            project_symbols(["'unterminated"], paths=['old.mpas'])

    def test_literal_assignment_preserves_comments_and_maps(self):
        source = "program P; var s:string[8]; begin s {string} := 'ABC'; MissingName:=0; end."
        generated, mapping = translate(source)
        self.assertIn('array[0..8] of System.Byte', generated)
        self.assertIn("MikroStringAssignLiteral(s {string} , 'ABC')", generated)
        self.assertEqual(original_location(mapping, 1, generated.index('MissingName')+1),
                         (1, source.index('MissingName')+1))

    def test_open_string_forwarding(self):
        source = 'unit P; procedure F(var a,b:string); implementation procedure F(var a,b:string); begin a:=b; end; end.'
        generated, _ = translate(source)
        self.assertEqual(generated.count('var a,b:array of System.Byte'), 2)
        self.assertIn('MikroStringCopy(a,b)', generated)

    def test_unimplemented_strings_fail_before_fpc(self):
        sources = [
            'program P; var s:string; begin end.',
            'program P; var s:string[N]; begin end.',
            'program P; var s:string[0]; begin end.',
            'program P; var s:string[65535]; begin end.',
            'program P; type T=string[8]; begin end.',
            'program P; var s:array[0..2]of string[8]; begin end.',
            'program P; type T=record s:string[8]; end; begin end.',
            'program P; procedure F(s:string); begin end; begin end.',
            'program P; procedure F(const s:string); begin end; begin end.',
            'program P; procedure F(var s:string[8]); begin end; begin end.',
            'program P; function F:string; begin end; begin end.',
            'program P; var s:string[8]; procedure F(s:byte); begin end; begin end.',
            "program P; var s:string[2]; begin s:='long'; end.",
            "program P; var s:string[8]; begin s:='A'+'B'; end.",
            'program P; var s,t:string[8]; begin s:=t+t; end.',
            'program P; var s,t:string[8]; begin if s=t then begin end; end.',
            'program P; var s:string[8]; begin UnknownRoutine(s); end.',
            'program P; var s:string[4]; begin LongWordToHex(0,s); end.',
            'program P; var s:string[8]; t:string[9]; begin s:=t; end.',
            'program P; procedure F(var s:string); begin n:=SizeOf(s); end; begin end.',
            'program P; procedure F(var s:string); begin n:=dword(@s); end; begin end.',
            "program P; procedure F(var s:string); begin s:='A'; end; begin end.",
            "program P; var s:string[8]; begin s:='it''s'; end.",
            "program P; var s:string[8]; begin s:='\u0410'; end.",
        ]
        for source in sources:
            with self.subTest(source=source), self.assertRaisesRegex(CompatibilityError, 'MP016'):
                translate(source)

    def test_literals_outside_supported_assignment_still_fail(self):
        for source in ["program P; begin x:='a'; end.", 'program P; begin x:=#13; end.']:
            with self.subTest(source=source), self.assertRaisesRegex(CompatibilityError, 'MP001'):
                translate(source)

    def test_external_string_variables_are_not_mistaken_for_native_arrays(self):
        with self.assertRaisesRegex(CompatibilityError, 'MP016'):
            translate('program P; uses U; begin U.Text:=U.Text; end.', project_strings={'text'})

    def test_length_lowering_and_source_map(self):
        source = 'program P; var s:string[300]; begin n:=Length {note}(s); MissingName:=0; end.'
        generated,mapping=translate(source)
        self.assertIn('MikroStringLength {note}(s)',generated)
        self.assertEqual(original_location(mapping,1,generated.index('MissingName')+1),
                         (1,source.index('MissingName')+1))
        unit = 'unit P; procedure F(var s:string); implementation procedure F(var s:string); begin n:=Length(s); end; end.'
        self.assertIn('MikroStringLength(s)',translate(unit)[0])
        self.assertIn('SizeOf(MikroStringLength(s))',translate(
            'program P; var s:string[8]; begin n:=SizeOf(Length(s)); end.')[0])

    def test_length_unknown_or_ambiguous_types_fail(self):
        for source in [
            'program P; begin n:=Length(unknown); end.',
            'program P; var a:array[0..8]of byte; begin n:=Length(a); end.',
            'program P; var s:string[8]; begin n:=Length(); end.',
            'program P; var s:string[8]; begin n:=Length(s,s); end.',
            'program P; var s:string[8]; begin n:=Length(s[0]); end.',
            'program P; var s:string[8]; begin n:=Length((s)); end.',
            'program P; var s:string[8]; begin n:=System.Length(s); end.',
            'program P; var s:string[8]; begin n:=@Length; end.',
            'program P; function Length:word; begin Result:=0; end; begin end.',
            'program P; var Length:word; begin end.',
            'program P; var s:string[8]; procedure F(s:byte); begin n:=Length(s); end; begin end.',
        ]:
            with self.subTest(source=source), self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate(source)
        with self.assertRaisesRegex(CompatibilityError,'MP016'):
            translate('program P; var s:string[8]; begin n:=Length(s); end.',project_routines={'length'})

    def test_length_arithmetic_is_not_silently_promoted(self):
        for expression in ['Length(s)-1', '(Length(s))-1', '1+Length(s)',
                           '-Length(s)', 'Length(s)*2', 'Length(s) div 2',
                           'Length(s) mod 2', 'Length(s) shr 1', 'Length(s) < -1']:
            with self.subTest(expression=expression), self.assertRaisesRegex(CompatibilityError,'integer-promotion'):
                translate('program P; var s:string[8]; begin n:='+expression+'; end.')
        # This stage conservatively rejects arithmetic elsewhere in the statement too.
        with self.assertRaisesRegex(CompatibilityError,'integer-promotion'):
            translate('program P; var s:string[8]; begin if Length(s)>0 then n:=n+1; end.')


if __name__ == '__main__': unittest.main()
