import unittest
from compat.frontend import translate,CompatibilityError,original_location
from compat.strings import project_symbols


class CharStorageTests(unittest.TestCase):
    def test_zero_based_ranges_and_capacity(self):
        source="program P;const N=8;var a:array[0..N-1]of char;one:array[0..0]of char;begin a:='12345678';one:='X';Missing:=0;end."
        result,mapping=translate(source)
        self.assertIn('a:array[0..8] of System.Byte',result)
        self.assertIn('one:array[0..1] of System.Byte',result)
        self.assertEqual(original_location(mapping,1,result.index('Missing')+1),(1,source.index('Missing')+1))
        for expression in ['-1..7','4..2','0..65534','0..N*2','0..-1','0..1,0..2']:
            with self.subTest(expression=expression),self.assertRaises(CompatibilityError):
                translate('program P;const N=8;var a:array['+expression+']of char;begin end.')

    def test_interface_capacity_can_follow_a_procedure_prototype(self):
        layout = ('unit BufferUnit; Procedure Init; const Count=136; implementation '
                  'var Storage:array[Count+10] of Char; Procedure Init; begin end; end.')
        self.assertIn('Storage:array[0..146] of System.Byte', translate(layout)[0])
        for changed in (
            layout.replace('Procedure Init;', 'Procedure Init(const Count: Word);'),
            layout.replace('const Count=136;', 'const Count:Word=136;'),
            layout.replace('const Count=136; implementation', 'implementation'),
        ):
            with self.subTest(changed=changed), self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate(changed)

    def test_bounded_memcpy_from_char_array(self):
        layout = ('program P; var Destination:array[1..9] of DWord; '
                  'Source:array[0..145] of Char; begin '
                  'memcpy(@Destination[1],@Source[0],4*9); end.')
        self.assertIn('MikroMemcpy(@Destination[1],@Source[0],4*9)', translate(layout)[0])
        for changed in (
            layout.replace('4*9', '37'),
            layout.replace('Destination[1]', 'Destination[2]'),
            layout.replace('Source[0]', 'Source[111]'),
            layout.replace('Source[0]', 'Source[Index]'),
            layout.replace('of DWord;', 'of Word;'),
            layout.replace('begin memcpy', 'procedure memcpy(D,S:Pointer;N:Word); begin end; begin memcpy'),
        ):
            with self.subTest(changed=changed), self.assertRaisesRegex(CompatibilityError, 'MP016'):
                translate(changed)

    def test_imported_record_type_and_element_guards(self):
        sources=['unit U;type R=record s:array[0..6]of char;end;implementation end.',
                 "program P;uses U;var a:R;begin a.s:='AB';n:=byte(a.s[0]);end."]
        routines,strings,aliases,records=project_symbols(sources,with_records=True)
        self.assertEqual(records['r']['s'],('char_array',7,0))
        result=translate(sources[1],project_records=records)[0]
        self.assertIn('MikroStringAssignLiteral(a.s,',result)
        for statement in ['n:=a.s[0]+1','n:=SizeOf(a.s[0]+1)','a.s[0]:=n','inc(a.s[0])']:
            with self.subTest(statement=statement),self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate('program P;uses U;var a:R;begin '+statement+';end.',project_records=records)

    def test_compound_fields_still_fail(self):
        for source in [
            'program P;type R=record s:array[2]of array[7]of char;end;begin end.',
            'program P;type R=record s:array[4..2]of char;end;var a:R;begin end.',
            'program P;type R=record s:array[7]of char;end;var p:^R;begin p^.s:=p^.s;end.',
        ]:
            with self.subTest(source=source),self.assertRaisesRegex(CompatibilityError,'MP016'):translate(source)


if __name__=='__main__':unittest.main()
