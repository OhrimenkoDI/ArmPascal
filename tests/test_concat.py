import unittest
from compat.frontend import translate,CompatibilityError,original_location


class VariableConcatTests(unittest.TestCase):
    def test_typed_parts_self_reference_and_maps(self):
        source="program P; var s,t:string[8]; begin s:=s {a}+ '-' {b}+t+#13+#10; MissingName:=0; end."
        result,mapping=translate(source)
        self.assertIn('__APCConcat(s,[__APCConcatSource(s)',result)
        self.assertIn('__APCConcatLiteral(#45,1)',result)
        self.assertIn('__APCConcatSource(t)',result)
        self.assertIn('__APCConcatLiteral(#13,1)',result)
        self.assertIn('{a}',result);self.assertIn('{b}',result)
        self.assertEqual(original_location(mapping,1,result.index('MissingName')+1),
                         (1,source.index('MissingName')+1))

    def test_fixed_self_append_merges_literal_suffix_and_keeps_locations(self):
        source = ("program P; var s,t:string[8]; begin "
                  "s:=S {prefix}+t {text}+ ' '+#13+#10; MissingName:=0; end.")
        result, mapping = translate(source)
        self.assertRegex(result, r'__APCConcatAppend\(s,\s*\{prefix\}t\s+\{text\},\s*#32#13#10\s*\)')
        self.assertEqual(original_location(mapping, 1, result.index('MissingName')+1),
                         (1, source.index('MissingName')+1))

    def test_fields_fixed_inputs_and_open_destination(self):
        source="program P; type T=record s:string[8]; end; var a:T; input:string[8]; begin a.s:=a.s+input; end."
        self.assertIn('__APCConcat(a.s,[__APCConcatSource(a.s),',translate(source)[0])
        source='program P; procedure F(var d:string; var s:string[8]); begin d:=s+s; end; begin end.'
        self.assertIn('__APCConcat(d,[__APCConcatSource(s),__APCConcatSource(s)])',translate(source)[0])

    def test_fixed_indexed_string_elements_use_one_snapshot(self):
        src = ("program P; var s,t:string[8]; begin "
               "s:='AB'+t {read}[6]+s[0]+'_'; s:=s+t[2]+'END'; end.")
        code = translate(src)[0]
        self.assertIn('__APCConcatIndexed(s,',code)
        self.assertIn('__APCConcatElement(t {read}[6])',code)
        self.assertIn('__APCConcatElement(s[0])',code)
        self.assertIn('__APCConcatSource(s),__APCConcatElement(t[2])',code)
        for invalid in (
            src.replace("'AB'+", "'A'+"),
            src.replace('var s,t:string[8];', 'var s:string[8]; t:array[8] of Char;'),
            "program P; procedure F(var s:string[8]; var t:string); begin s:='AB'+t[0]+'CD'; end; begin end.",
        ):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate(invalid)


    def test_long_append_accepts_one_fixed_char_buffer(self):
        source = ("program P;var S:string[300];T:array[7] of Char;begin "
                  "S:=S {left}+'='+T {right}+#13+#10;end.")
        code, _ = translate(source)
        self.assertIn('MikroStrings.__APCAppendParts(S,', code)
        self.assertIn('#61,', code)
        self.assertIn('T,#13#10)', code)
        self.assertIn('{left}', code)
        self.assertIn('{right}', code)

    def test_a_leading_open_parameter_can_receive_a_literal_suffix(self):
        source = ("program P; var Text:string[96]; Other:string[8]; "
                  "procedure FormatKey(var Prefix:string); "
                  "begin Text:=Prefix+'.Kp'+#13+#10; end; begin end.")
        code = translate(source)[0]
        self.assertIn('__APCConcat(Text,[__APCConcatSource(Prefix),',code)
        for old,new in (("Prefix+'.Kp'","'.Kp'+Prefix"),
                        ("+'.Kp'",'+Other'),('Text:string[96]','Text:string[1024]')):
            with self.subTest(new=new),self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate(source.replace(old,new))

    def test_long_append_accepts_multiple_fixed_sources(self):
        source = ("program P; var Buffer:string[1024]; Key:string[32]; Digits:string[7]; "
                  "begin Buffer:=Buffer {keep}+'AS5600 '+Key+'='+Digits+#13+#10; end.")
        code = translate(source)[0]
        self.assertIn('MikroStrings.__APCAppendConcat(Buffer,[',code)
        self.assertIn('__APCConcatSource(Key)',code)
        self.assertIn('__APCConcatSource(Digits)',code)
        self.assertIn('{keep}',code)
        for old,new in (('Digits:string[7]','Digits:string[300]'),
                        ('+Digits','+Digits[0]+Digits'), ('+Key','+unknown')):
            with self.subTest(new=new),self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate(source.replace(old,new))

    def test_unsafe_or_complex_inputs_are_rejected(self):
        for expression in ['t+unknown','t+Length(t)','t+(t)','t+t[9]','t[0]+t','t+t[i]',"t+#0", "t+'can''t'",'+'.join(['t']*17)]:
            with self.subTest(expression=expression),self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate('program P; var s,t:string[8]; begin s:='+expression+'; end.')
        for source in [
            'program P; var s:string[300]; begin s:=s+s; end.',
            'program P; procedure F(var s,t:string); begin s:=t+t; end; begin end.',
            "program P; var s:string[2];t:string[8]; begin s:=t+'long';end.",
        ]:
            with self.subTest(source=source),self.assertRaisesRegex(CompatibilityError,'MP016'):translate(source)
        with self.assertRaisesRegex(CompatibilityError,'MP015'):
            translate('program P; procedure __APCConcat; begin end; begin end.')


if __name__=='__main__':unittest.main()
