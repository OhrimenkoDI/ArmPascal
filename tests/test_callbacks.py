import unittest
from compat.frontend import translate, CompatibilityError, original_location

HEADER = 'program P;type T=function(p:^byte;n:byte):byte;'


class CallbackTests(unittest.TestCase):
    def test_code_pointer_conversion_and_original_location(self):
        source = HEADER+'var C:^ {pointer} T;begin C:=nil;C^ (nil,1);Missing:=0;end.'
        generated,mapping=translate(source)
        self.assertIn('C: {pointer} T;',generated)
        self.assertIn('C (nil,1)',generated)
        self.assertIn('p:System.PByte',generated)
        self.assertEqual(original_location(mapping,1,generated.index('Missing')+1),
                         (1,source.index('Missing')+1))

    def test_fields_and_three_verified_signatures(self):
        source = ('program P;type A=function(p:^byte):byte;'
                  'B=function(p:^byte;q:^byte):byte;'
                  'C=function(p:^byte;n:byte):byte;'
                  'R=record X:^A;Y:^B;Z:^C;end;var Value:R;'
                  'begin Value.X^(nil);Value.Y(nil,nil);end.')
        generated,_=translate(source)
        self.assertIn('X:A;Y:B;Z:C',generated)
        self.assertIn('Value.X(nil)',generated)

    def test_word_value_and_shadowing(self):
        from compat.callback_project import CallbackProject
        src = HEADER.replace('n:byte', 'n:Word')+'var C:^T;begin C^(nil,65535);end.'
        text, _ = translate(src)
        self.assertIn('C(nil,65535)', text)
        self.assertIn('n:Word', text)
        for formal in ('var n:Word', 'const n:Word', 'n:^Word', 'n:Integer'):
            with self.subTest(formal=formal), self.assertRaisesRegex(CompatibilityError, 'MP018'):
                translate(src.replace('n:Word', formal))
        with self.assertRaisesRegex(CompatibilityError, 'shadows the verified Word'):
            translate(src.replace('type T=', 'type Word=Byte; T='))
        main = src.replace('type T=', 'uses Alias; type T=')
        unit = 'unit Alias;interface type Word=Byte;implementation end.'
        project = CallbackProject([main, unit], ['main', 'alias'])
        with self.assertRaisesRegex(CompatibilityError, 'shadows the verified Word'):
            translate(main, 'main', project_callbacks=project)

    def test_grouped_pointer_arguments_keep_location(self):
        src = ('program P;type T=function(P, {alias} Q : ^Byte):Byte;'
               'var C:^T;begin C^(nil,nil);Missing:=0;end.')
        out, mapping = translate(src)
        self.assertIn('P, {alias} Q : System.PByte', out)
        self.assertIn('C(nil,nil)', out)
        for token in ('Q :', 'Missing'):
            self.assertEqual(original_location(mapping, 1, out.index(token)+1), (1, src.index(token)+1))

    def test_invalid_or_unverified_parameter_groups(self):
        for group in ('P,p:^Byte', 'P:^Byte;p:^Byte', 'P,Q,R:^Byte', 'P,,Q:^Byte',
                      'P Q:^Byte', ',Q:^Byte', 'P,:^Byte', 'P,Q:^Word', 'P,Q:^Byte;',
                      'var P,Q:^Byte', 'const P,Q:^Byte', 'P,Q:^Byte;N:Word', 'P,Q:'):
            with self.subTest(group=group), self.assertRaisesRegex(CompatibilityError, 'MP018'):
                translate(f'program P;type T=function({group}):Byte;var C:^T;begin end.')

    def test_local_pointer_reuses_callback_name_in_one_scope(self):
        src = (HEADER+'var C:^T;'
               'procedure Before;begin C^(nil,42);end;'
               'procedure F;var C:^byte;begin c^:=1;end;'
               'procedure Hidden(c:^Byte);begin if c^=1 then begin C^:=4;end;end;'
               'procedure After;begin C^(nil,2);end;'
               'begin C^(nil,3);end.')
        out, mapping = translate(src)
        for expected in ('Before;begin C(nil,42)', 'var C:System.PByte;begin c^:=1',
                         'Hidden(c:System.PByte);begin if c^=1 then begin C^:=4;',
                         'After;begin C(nil,2)', 'begin C(nil,3)'):
            self.assertIn(expected, out)
        for token in ('c^:=1', 'C^:=4', 'nil,2', 'nil,3'):
            self.assertEqual(original_location(mapping, 1, out.index(token)+1), (1, src.index(token)+1))

    def test_imported_callback_and_local_callback_or_byte(self):
        from compat.callback_project import CallbackProject
        unit = 'unit Storage;type T=function(P:^Byte):Byte;var C:^T;implementation end.'
        src = ('program Demo;uses Storage;'
               'procedure A;var C:^T;begin C^(nil);end;'
               'procedure B;var c:Byte;begin c:=42;end;'
               'procedure D;var c:^Byte;begin c^:=42;end;'
               'begin C^(nil);end.')
        project = CallbackProject([src, unit], ['demo', 'storage'])
        text, _ = translate(src, 'demo', project_callbacks=project)
        self.assertIn('var C:T;begin C(nil)', text)
        self.assertIn('c:=42;', text)
        self.assertIn('c^:=42;', text)
        self.assertTrue(text.endswith('begin C(nil);end.'))

    def test_record_field_is_not_a_module_variable(self):
        from compat.callback_project import CallbackProject
        src = 'program Demo;uses Storage;procedure F;var C:^Byte;begin C^:=4;end;begin end.'
        unit = 'unit Storage;type T=function(P:^Byte):Byte; R=record C:^T;end;implementation end.'
        project = CallbackProject([src, unit], ['demo', 'storage'])
        with self.assertRaisesRegex(CompatibilityError, 'direct module variable'):
            translate(src, 'demo', project_callbacks=project)
        with self.assertRaisesRegex(CompatibilityError, 'direct module variable'):
            translate(HEADER+'R=record C:^T;end;procedure F;var C:^Byte;begin end;begin end.')

    def test_shadowing_rejects_ambiguous_locals(self):
        for routine in ('procedure F;var C:^byte;C:Byte;begin end;',
                        'procedure F(C:^byte);var C:^T;begin end;',
                        'procedure F;var C:^Word;begin end;',
                        'procedure F;var C:^Byte;begin C^(nil,3);end;',
                        'procedure F(var C:Byte);begin end;',
                        'procedure F;var C:^Byte;procedure Nested;begin end;begin end;',
                        'procedure F;var C:^Byte;begin end;procedure G;begin C^:=0;end;'):
            with self.subTest(routine=routine), self.assertRaisesRegex(CompatibilityError, 'MP018'):
                translate(HEADER+'var C:^T;'+routine+'begin end.')

    def test_unverified_boundaries_rejected(self):
        sources = [
            HEADER.replace('program P;', 'unit P;')+'implementation end.',
            HEADER+'procedure Outside;external;begin end.',
            HEADER+'var C:^T;begin C^:=nil;end.',
            HEADER+'type P=^T;begin end.',
            HEADER+'var C:T;begin end.',
            HEADER+'var C:array[2]of ^T;begin end.',
            HEADER+'procedure Use(C:^T);begin end;begin end.',
            HEADER+'function Get:^T;begin end;begin end.',
            HEADER+'var C:^T;procedure F;var C:^byte;begin end;begin C^:=2;end.',
            HEADER+'type R=record C:^T;end;procedure C;begin end;begin end.',
            HEADER+'var C:^T;procedure F;const C=1;begin end;begin end.',
            HEADER+'type R=record C:^T;end;S=record C:^T;end;begin end.',
            HEADER.replace('n:byte','n:dword')+'begin end.',
            HEADER.replace('function','procedure')+'begin end.',
            HEADER+'var C:^T;begin asm end;end.',
            'program P;procedure F;type T=function(p:^byte):byte;begin end;begin end.',
        ]
        for source in sources:
            with self.subTest(source=source), self.assertRaisesRegex(CompatibilityError,'MP018'):
                translate(source)

    def test_ordinary_object_pascal_and_other_pointers_unchanged(self):
        source='program P;type PB=^byte;T=function(p:PB):byte;R=record n:word;end;var C:T;V:^R;begin V^.n:=1;end.'
        generated,_=translate(source)
        self.assertIn('C:T',generated)
        self.assertIn('V:^R',generated)


if __name__=='__main__':unittest.main()
