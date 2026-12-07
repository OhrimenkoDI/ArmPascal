import unittest
from compat.frontend import translate,CompatibilityError,original_location
from test_string_imports import convert


class CharCallTests(unittest.TestCase):
    def test_program_and_grouped_byte_parameters(self):
        src='program P;var B:array[2..3]of char;procedure Take(x,y:byte);begin end;begin Take(B[2],B[3]);end.'
        code,_=translate(src,'probe')
        self.assertIn('Take(B[2],B[3])',code)
        self.assertIn('Byte',code)

    def test_interface_implementation_and_imported_buffer(self):
        store='unit Store;var Buffer:array[0..3]of char;implementation end.'
        src='unit Worker;uses Store;procedure Take(x:byte);implementation procedure Take(x:byte);begin end;procedure Run;begin\nTake(Buffer[0]);Missing:=0;end;end.'
        code,mapping=convert(src,store)
        self.assertIn('Take(Buffer[0])',code)
        line=next(i for i,s in enumerate(code.splitlines(),1) if 'Missing' in s)
        col=code.splitlines()[line-1].index('Missing')+1
        self.assertEqual(original_location(mapping,line,col),(2,src.splitlines()[1].index('Missing')+1))

    def test_reference_unknown_overload_nested_and_shadowed_rejected(self):
        for decl in [
            'procedure Take(var x:byte);begin end;',
            'procedure Take(const x:byte);begin end;',
            'procedure Take(out x:byte);begin end;',
            'procedure Take(x:char);begin end;',
            'procedure Take(x:word);begin end;',
            'procedure Take(x:byte);external;',
            'procedure Take(x:byte);forward;',
            'procedure Take(x:byte);overload;begin end;',
            'procedure Take(x:byte);begin end;procedure Take(x:word);begin end;',
            'procedure Outer;procedure Take(x:byte);begin end;begin end;',
            'procedure Take(x:byte);begin end;procedure Other(Take:word);begin end;',
            'type Byte=word;procedure Take(x:byte);begin end;',
            'procedure Take(x:byte);begin end;procedure Other(Byte:word);begin end;',
            'procedure Byte(x:word);begin end;procedure Take(x:byte);begin end;',
            '',
        ]:
            with self.subTest(decl=decl),self.assertRaises(CompatibilityError):
                translate('program P;var B:array[2..3]of char;'+decl+'begin Take(B[2]);end.','probe')

    def test_bad_arguments_remain_guarded(self):
        for call in ['Take(B[2]+1)','Take(B[2],0)','Take(B[2+0])','Take((B[2]))','Other.Take(B[2])','Take(B[2]^)', 'Take(@B[2])']:
            with self.subTest(call=call),self.assertRaises(CompatibilityError):
                translate('program P;var B:array[2..3]of char;procedure Take(x:byte);begin end;begin '+call+';end.','probe')

    def test_imported_routine_or_primitive_shadow_not_inferred(self):
        for unit in ['unit Other;procedure Take(x:byte);implementation procedure Take(x:byte);begin end;end.',
                     'unit Other;type Byte=word;implementation end.']:
            with self.subTest(unit=unit),self.assertRaises(CompatibilityError):
                convert('program P;uses Other;var B:array[0..1]of char;procedure Take(x:byte);begin end;begin Take(B[0]);end.',unit)
        with self.assertRaises(CompatibilityError):
            convert('program P;uses Other;var B:array[0..1]of char;begin Take(B[0]);end.',
                'unit Other;procedure Take(x:byte);implementation procedure Take(x:byte);begin end;end.')


if __name__=='__main__':unittest.main()
