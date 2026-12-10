import unittest
from compat.frontend import translate, CompatibilityError, original_location
from compat.strings import project_symbols


class StringFrontendTests(unittest.TestCase):
    def test_local_constant_capacities_and_aliases(self):
        source = ("program P; const Base=6; Extra=Base+1; type T=string[(Extra+2)-1]; "
                  "var s:string[Base+2]; procedure F(var a:string[Extra+1]); begin a:='Q'; end; "
                  "begin s:='ABC'; MissingName:=0; end.")
        generated, mapping = translate(source)
        self.assertIn('T=array[0..8] of System.Byte', generated)
        self.assertIn('s:array[0..8] of System.Byte', generated)
        self.assertIn('a:__APCString8', generated)
        self.assertEqual(original_location(mapping,1,generated.index('MissingName')+1),
                         (1,source.index('MissingName')+1))
        self.assertEqual(project_symbols([source], with_types=True)[2]['t'], 8)
        generated, _ = translate('program P; type T=string[0x8]; var s:string[0x8]; begin n:=0x10; end.')
        self.assertIn('T=array[0..8] of System.Byte', generated)
        self.assertIn('s:array[0..8] of System.Byte', generated)
        self.assertIn('n:=$10', generated)

    def test_capacity_constants_reject_unverified_arithmetic_and_scope(self):
        for expression in ['8*2','8 div 2','8 shl 1','65534+1-1','1-2+3','-1','1.5','Missing', 'N']:
            source = 'program P; var s:string['+expression+']; begin end.'
            with self.subTest(expression=expression), self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate(source)
        for declarations in [
            'const N:word=8;',
            'const N=8; procedure F(N:byte); begin end;',
            'const N=8; procedure N; begin end;',
            'const N=8; type R=record N:byte; end;',
            'const N=M; M=N;',
            'const N=8; procedure F; const N=9; begin end;',
            'procedure F; const N=8; begin end;',
            'const N=M; M=8;',
        ]:
            with self.subTest(declarations=declarations), self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate('program P; '+declarations+' var s:string[N]; begin end.')
        with self.assertRaisesRegex(CompatibilityError, 'precede'):
            translate('program P; var s:string[N]; const N=8; begin end.')

    def test_fixed_parameter_types_are_inserted_after_uses(self):
        bodies = [
            'program P; uses U;',
            'unit P; uses U;',
            'unit P; interface uses U;',
            'unit P; interface',
        ]
        for header in bodies:
            source = header + ' procedure F(var s:string[8]);'
            if header.startswith('unit'): source += ' implementation'
            source += " procedure G(var t:string[8]); begin t:='Q'; n:=SizeOf(t); MissingName:=0; end; end."
            generated, mapping = translate(source)
            with self.subTest(header=header):
                self.assertEqual(generated.count('__APCString8 = array[0..8]'), 1)
                self.assertIn('s:__APCString8', generated)
                self.assertIn('t:__APCString8', generated)
                self.assertLess(generated.index('uses '), generated.index('type __APCString8'))
                self.assertLess(generated.index('type __APCString8'), generated.index('procedure F'))
                self.assertEqual(original_location(mapping,1,generated.index('MissingName')+1),
                                 (1,source.index('MissingName')+1))

    def test_fixed_parameter_invalid_forms_fail(self):
        for form in ['var s:string[0]', 'var s:string[65535]', 'var s:string[N]',
                     'const s:string[8]', 's:string[8]']:
            with self.subTest(form=form), self.assertRaisesRegex(CompatibilityError, 'MP016'):
                translate('program P; procedure F('+form+'); begin end; begin end.')
        with self.assertRaisesRegex(CompatibilityError, 'MP015'):
            translate('program P; var __APCString8:byte; begin end.')
        with self.assertRaisesRegex(CompatibilityError, 'capacity'):
            translate("program P; procedure F(var s:string[2]); begin s:='long'; end; begin end.")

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

    def test_named_strings_and_chained_aliases(self):
        source = ("program P; type T=string[8]; U=T; var s:T; t2:U; "
                  "procedure F(var a:T); begin a:='Q'; n:=SizeOf(a); end; "
                  "begin s:='ABC'; t2:=s; n:=SizeOf(U); n:=Length(t2); end.")
        generated, _ = translate(source)
        self.assertIn('T=array[0..8] of System.Byte; U=T', generated)
        self.assertIn("MikroStringAssignLiteral(a,'Q')", generated)
        self.assertIn('MikroStringCopy(t2,s)', generated)
        self.assertIn('MikroStringLength(t2)', generated)

    def test_named_strings_across_units_and_imported_variable_guard(self):
        sources = ['unit U; type T=string[8]; implementation end.',
                   'unit V; uses U; type T2=T; var shared:T2; implementation end.',
                   'program P; uses U,V; var a:T2; begin a:=a; end.']
        routines, strings, aliases = project_symbols(sources, with_types=True)
        self.assertEqual(aliases, {'t':8, 't2':8})
        self.assertIn('shared', strings)
        self.assertIn('MikroStringCopy(a,a)', translate(sources[2], project_routines=routines,
            project_strings=strings, project_string_types=aliases)[0])
        with self.assertRaisesRegex(CompatibilityError, 'Imported string'):
            translate('program P; uses V; begin shared:=shared; end.',
                      project_strings=strings, project_string_types=aliases)

    def test_named_string_unsupported_uses_and_collisions_fail(self):
        for suffix in [
            'var a:array[0..1,0..1] of T; begin end.',
            'procedure F(a:T); begin end; begin end.',
            'procedure F(const a:T); begin end; begin end.',
            'function F:T; begin end; begin end.',
            'var a:T; begin x:=T(a); end.',
            'var a:T; begin x:=High(T); end.',
            'type P=^T; begin end.',
        ]:
            with self.subTest(suffix=suffix), self.assertRaisesRegex(CompatibilityError, 'MP016'):
                translate('program P; type T=string[8]; '+suffix)
        for declaration in ['T=string[0]', 'T=string[65535]', 'T=string[N]']:
            with self.subTest(declaration=declaration), self.assertRaisesRegex(CompatibilityError, 'MP016'):
                translate('program P; type '+declaration+'; var a:T; begin end.')
        aliases = project_symbols(['unit U; type T=string[8]; implementation end.',
                                   'unit V; type T=string[9]; implementation end.'], with_types=True)[2]
        self.assertIsNone(aliases['t'])
        with self.assertRaisesRegex(CompatibilityError, 'ambiguous'):
            translate('program P; var a:T; begin end.', project_string_types=aliases)
        with self.assertRaisesRegex(CompatibilityError, 'ambiguous'):
            translate('program P; begin n:=SizeOf(T); end.', project_string_types=aliases)

    def test_fixed_string_array_elements(self):
        prefix = ("program P;type T=string[8];const Last=2+2;"
                  "var Names:array[2..Last] of T;I:Word; B:Boolean;")
        source = (prefix + " procedure SetText(var Value:T);begin Value:='z';end;"
                  " begin Names[I]:='a';Names[2]:=Names[I];SetText(Names[I]);"
                  "if I<Length(Names[2]) then I:=I+1;end.")
        code = translate(source, target='STM32H743VI')[0]
        self.assertIn("MikroStringAssignLiteral(Names[I],'a')",code)
        self.assertIn("MikroStringCopy(Names[2],Names[I])",code)
        self.assertIn('SetText(Names[I])',code)
        self.assertIn('if I<MikroStringLength(Names[2]) then I:=I+1',code)
        for statement in ("Names[1]:='a'", "Names[B]:='a'", "Names[I+1]:='a'"):
            with self.subTest(statement=statement), self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate(prefix+' begin '+statement+';end.',target='STM32H743VI')

    def test_alias_resolution_is_independent_of_module_order(self):
        from itertools import permutations
        sources = ['unit U; type A=string[8]; implementation end.',
                   'unit V; type A=B; B=C; implementation end.',
                   'unit W; type C=string[8]; implementation end.']
        for order in permutations(sources):
            self.assertEqual(project_symbols(order, with_types=True)[2], {'a':8,'b':8,'c':8})
        sources[2] = 'unit W; type C=string[9]; implementation end.'
        for order in permutations(sources):
            self.assertEqual(project_symbols(order, with_types=True)[2], {'a':None,'b':9,'c':9})

    def test_unimplemented_strings_fail_before_fpc(self):
        sources = [
            'program P; var s:string; begin end.',
            'program P; var s:string[N]; begin end.',
            'program P; var s:string[0]; begin end.',
            'program P; var s:string[65535]; begin end.',
            'program P; var s:array[0..2]of string[8]; begin end.',
            'program P; procedure F(s:string); begin end; begin end.',
            'program P; procedure F(const s:string); begin end; begin end.',
            'program P; function F:string; begin end; begin end.',
            'program P; var s:string[8]; procedure F(s:byte); begin end; begin end.',
            "program P; var s:string[2]; begin s:='long'; end.",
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

    def test_fixed_var_string_literals_receive_independent_named_buffers(self):
        source = ("program P; type TName=string[12]; TScale=string[8]; "
                  "procedure Observe(N:Word;var Caption:TName;var LowText,HighText:TScale); "
                  "begin LowText[0]:='Z'; end; "
                  "begin Observe(1,'Sensor','123','123'); Observe(2,'Sensor','','1'); end.")
        code = translate(source)[0]
        self.assertEqual(code.count('procedure __APCStringFixedLiteral0'), 1)
        self.assertIn('__APCStringBuffer1: TName; __APCStringBuffer2: TScale; __APCStringBuffer3: TScale;',code)
        self.assertIn('Observe(__APCStringKey, __APCStringBuffer1, __APCStringBuffer2, __APCStringBuffer3);',code)
        self.assertIn("__APCStringFixedLiteral0(1,'Sensor','123','123')",code)
        with self.assertRaisesRegex(CompatibilityError, 'has 9 bytes, but capacity is 8'):
            translate(source.replace("'123','123'","'123','1000000.0'"))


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

    def test_appends_char_from_a_local_named_byte_array_with_computed_index(self):
        source = ("program P; type TPayload=array[1..300] of Byte; "
                  "var Payload:TPayload; Text:string[12]; Index:Word; "
                  "begin Text:=Text+Char(Payload[17+Index]); end.")
        code, _ = translate(source)
        self.assertIn("MikroStrings.__APCTailChar(Text", code)
        self.assertIn("System.Byte(Char(Payload[17+Index]))", code)
        for finding in ('TPayload=array[1..300] of Word', 'TPayload=array[1..300] of Real',
                        'Index:Real', 'Payload[0]'):
            with self.subTest(finding=finding), self.assertRaisesRegex(CompatibilityError, 'MP016'):
                original = 'TPayload=array[1..300] of Byte' if finding.startswith('TPayload') else (
                    'Index:Word' if finding.startswith('Index') else 'Payload[17+Index]')
                translate(source.replace(original, finding))

    def test_appends_chr_of_a_byte_plus_a_constant(self):
        source = ("program P; var Text:string[8]; Digit:Byte; "
                  "begin Text:='a'; Text:=Text+Chr(48+Digit); end.")
        code = translate(source)[0]
        self.assertIn("MikroStrings.__APCTailChar(Text,'',",code)
        self.assertIn("System.Byte(48+Digit),'',True)",code)
        for old,new in (('Digit:Byte','Digit:Word'),('48+Digit','48+Digit+1'),
                        ('48+Digit','256+Digit'),('begin Text', 'var Chr:Byte; begin Text')):
            with self.subTest(new=new),self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate(source.replace(old,new))

    def test_fixed_result_appends_a_char_call_to_a_snapshot(self):
        source = ("program P; function Digit(N:Byte):Char; begin Result:='F'; end; "
                  "function Render(N:Byte):string[4]; "
                  "begin Result:='A'; if N>0 then Result:=Result+Digit(N); end; begin end.")
        code = translate(source)[0]
        self.assertIn('if N>0 then begin MikroStrings.MikroStringCopy(__APCConcatSnapshot0,',code)
        self.assertIn("MikroStrings.__APCTailChar(__APCConcatSnapshot0,'',System.Byte(",code)
        self.assertIn('Digit(N)',code)
        self.assertEqual(code.count('MikroStrings.MikroStringCopy('),2)
        for old,new in (('Digit(N:Byte)','Digit(var N:Byte)'),('Digit(N);','Digit(N+1);')):
            with self.subTest(new=new),self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate(source.replace(old,new))

    def test_fixed_result_with_mixed_and_grouped_value_parameters(self):
        source = ("program P; var Text:string[8]; "
                  "function Render(V:Extended; A,B:Byte):string[4]; "
                  "begin Result:='T'; end; "
                  "begin Text:=Render(1.5,2,3); Text:='['+Render(2.5,3,4)+']'; end.")
        code, _ = translate(source)
        self.assertIn('Render(V:Extended; A,B:Byte):__APCString4', code)
        self.assertIn('MikroStringCopy(Text,Render(1.5,2,3))', code)
        self.assertIn("Render(2.5,3,4)", code)
        for old, new in (('Text:string[8]', 'Text:string[3]'),
                         ('Render(1.5,2,3)', 'Render(1.5,2)'),
                         ('Render(1.5,2,3)', 'Render(1.5,2,3)+Render(1.5,2,3)'),
                         ('A,B:Byte', 'var A,B:Byte')):
            with self.subTest(new=new), self.assertRaisesRegex(CompatibilityError, 'MP016'):
                translate(source.replace(old, new))

    def test_char_assignment_from_literal_plus_byte(self):
        source = ("program P; var Glyph:Char; Value,Divisor:DWord; "
                  "begin Glyph:='0'+Byte((Value div Divisor) mod 10); end.")
        code, _ = translate(source)
        self.assertIn('Glyph:=System.AnsiChar(System.Byte(48+Byte((Value div Divisor) mod 10)))', code)
        for old, new in (("(Value div Divisor) mod 10", "Value,Divisor"),
                         ("Byte((Value div Divisor) mod 10)", "Word(Value)"),
                         ("var Glyph", "type Byte=Word; var Glyph")):
            with self.subTest(new=new), self.assertRaisesRegex(CompatibilityError, 'MP017'):
                translate(source.replace(old, new))

    def test_length_guards_for_constant_capacity_and_word_usage(self):
        source = ("program P; const Cap=8192; var A,B:string[300]; Used:Word; "
                  "begin if (Length(A)+Length(B))>(Cap-Used) then X:=1; "
                  "if Length(A)<=Cap-Used then Y:=1; end.")
        code, _ = translate(source)
        self.assertIn('System.LongInt((MikroStringLength(A)+MikroStringLength(B)))', code)
        self.assertIn('System.LongInt(MikroStringLength(A))<=System.LongInt(Cap)-System.LongInt(Used)', code)
        for old, new in (('Used:Word', 'Used:DWord'), ('const Cap=8192', 'var Cap:Word'),
                         ('Length(A)+Length(B)', 'Length(A)*Length(B)'),
                         ('Length(A)<=Cap-Used then', 'Length(A)<=Cap-Used-1 then')):
            with self.subTest(new=new), self.assertRaisesRegex(CompatibilityError, 'MP016'):
                translate(source.replace(old, new))

    def test_byte_ordinal_sum_in_a_string_element(self):
        source = ("program P; type TPayload=record Text:string[5]; end; "
                  "var Packet:TPayload; Digit:Byte; begin Packet.Text[1]:='0'+Digit; end.")
        code, _ = translate(source)
        self.assertIn('Packet.Text[1]:=System.Byte(48)+Digit', code)
        for old, new in (('Digit:Byte','Digit:Word'), ('Digit:Byte','Digit:Real'),
                         ("'0'+Digit", "'0'+Unknown"), ("'0'+Digit", "'0'+Digit+1")):
            with self.subTest(new=new),self.assertRaisesRegex(CompatibilityError,'MP001'):
                translate(source.replace(old,new))

    def test_length_equality_widens_byte_offset_in_either_order(self):
        source = ("program P; var Text:string[80]; Position:Byte; "
                  "begin Match:=(Length(Text)=Position+10); "
                  "Match:=(Position+10=Length(Text)); end.")
        code, _ = translate(source)
        self.assertIn('MikroStringLength(Text)=System.LongWord(Position)+10', code)
        self.assertIn('System.LongWord(Position)+10=MikroStringLength(Text)', code)
        for replacement in ('Word','Real'):
            with self.subTest(replacement=replacement),self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate(source.replace('Position:Byte','Position:'+replacement))

    def test_checked_byte_offset_equality_in_a_fixed_string(self):
        source = ("program P; var Text:string[8]; Index:Byte; "
                  "begin Good:=(Text[Index+1]='Q') and (Text[Index+2]=#0); end.")
        code, _ = translate(source)
        self.assertIn('MikroStrings.__APCStringByteEquals(Text,System.LongWord(Index)+1,81)', code)
        self.assertIn('MikroStrings.__APCStringByteEquals(Text,System.LongWord(Index)+2,0)', code)
        with self.assertRaisesRegex(CompatibilityError,'MP001'):
            translate(source.replace('Index:Byte','Index:Word'))

    def test_strlen_reuses_bounded_length_and_preserves_user_declaration(self):
        source = ("program P; const FixedText:string[4]='abc'; var Text:string[320]; "
                  "begin N:=StrLen(Text); N:=SizeOf(StrLen(FixedText)); end.")
        code, _ = translate(source)
        self.assertIn('N:=MikroStrings.MikroStringLength(Text)', code)
        self.assertIn('SizeOf(MikroStrings.MikroStringLength(FixedText))', code)
        shadowed = 'program P; function StrLen(N:word):word; begin Result:=N; end; begin N:=StrLen(5); end.'
        user_code, _ = translate(shadowed)
        self.assertIn('N:=StrLen(5)', user_code)
        with self.assertRaisesRegex(CompatibilityError, 'MP016'):
            translate(source.replace('StrLen(Text)', 'StrLen(Text[0])'))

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
        for expression in ['Length(s)-2', '(Length(s))-1', '1+Length(s)',
                           '-Length(s)', 'Length(s)*2', 'Length(s) div 2',
                           'Length(s) mod 2', 'Length(s) shr 1', 'Length(s) < -1']:
            with self.subTest(expression=expression), self.assertRaisesRegex(CompatibilityError,'integer-promotion'):
                translate('program P; var s:string[8]; begin n:='+expression+'; end.')
        code = translate('program P; var s:string[8]; begin if Length(s)>0 then n:=n+1; end.')[0]
        self.assertIn('if MikroStringLength(s)>0 then n:=n+1', code)
        with self.assertRaisesRegex(CompatibilityError,'integer-promotion'):
            translate('program P; var s:string[8]; begin if Length(s)+1>0 then n:=1; end.')

    def test_byte_index_sum_compares_the_widened_index_to_length(self):
        src = ('program P; var S:string[300]; Offset:Byte; '
               'begin if (Length(S)>7+Offset) and Check(S[7+Offset]) '
               'then Consume(S[7+Offset]); if Offset+7<Length(S) then Consume(S[7+Offset]); end.')
        code = translate(src)[0]
        self.assertIn('(MikroStringLength(S)>7+System.LongWord(Offset))', code)
        self.assertIn('if System.LongWord(Offset)+7<MikroStringLength(S) then', code)
        self.assertIn('and Check(S[7+Offset]) then Consume(S[7+Offset])', code)
        for changed in (
            src.replace('Offset:Byte', 'Offset:Word'),
            src.replace('7+Offset', '256+Offset').replace('Offset+7<', 'Offset+256<'),
            src.replace('7+Offset', '7+Offset+1').replace('Offset+7<', 'Offset+7+1<'),
            src.replace('var S:', 'type LongWord=Word; var S:'),
        ):
            with self.subTest(changed=changed), self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate(changed)


    def test_length_minus_one_unsigned_lowering_preserves_map(self):
        source = 'program P; var s:string[8]; begin n:=Length(s) {a} - {b} 1; MissingName:=0; end.'
        generated,mapping=translate(source)
        self.assertIn('MikroStringLastIndex(s) {a}  {b} ',generated)
        self.assertEqual(original_location(mapping,1,generated.index('MissingName')+1),
                         (1,source.index('MissingName')+1))
        generated,_=translate('program P; var s:string[8]; begin if Length(s)>0 then for i:=0 to Length(s)-1 do F(s[i]); end.')
        self.assertIn('MikroStringLength(s)>0',generated)
        self.assertIn('to MikroStringLastIndex(s)',generated)
        for expression in ['Length(s)-1+1','(Length(s)-1)+1','-Length(s)-1',
                           'Length(s)-1-1','Length(s)-1 < -1','Length(s)-1 shl 1']:
            with self.subTest(expression=expression),self.assertRaisesRegex(CompatibilityError,'integer-promotion'):
                translate('program P; var s:string[8]; begin n:='+expression+'; end.')


if __name__ == '__main__': unittest.main()
