"""Only additional direct, unambiguous scalar locals may accompany a stable WITH."""
import unittest

from compat.frontend import CompatibilityError, translate


SOURCE = """program ExtraLocal;
type T=record Orig:Byte;Mirror:Word;end;
     PT=^T;
procedure Store;
var Item:T;
    Keep:Word;
    Ptr:PT;
begin
  Keep:=42;
  Ptr:=@Item;
  with Ptr^ do begin
    Orig:=255;
    Mirror:=Orig;
  end;
  Item.Mirror:=Keep;
end;
begin
  Store;
end.
"""
TEXT = 'TText=record Head:string[4];end;\n'


class ExtraLocalWithTests(unittest.TestCase):
    def assert_rejected(self, source, code='MP021', line=11, column=11):
        with self.assertRaises(CompatibilityError) as caught:
            translate(source, 'ExtraLocal.mpas')
        diagnostic = caught.exception
        self.assertEqual((diagnostic.code, diagnostic.line, diagnostic.column), (code, line, column))

    def test_extra_storage_before_between_after(self):
        for locals_ in (
            'Keep:Word; Item:T; Ptr:PT;',
            'Item:T; Keep:Word; Ptr:PT;',
            'Item:T; Ptr:PT; Keep:Word;',
            'Keep,Count:Word; Ptr:PT; Small:Byte; Item:T; Saved,Guard:DWord;',
            'Ptr:PT; Small:Byte; Keep:Word; Item:T;',
        ):
            src = SOURCE.replace('Item:T;\n    Keep:Word;\n    Ptr:PT;', locals_)
            for candidate in (src, src.replace('PT=^T;', '').replace('Ptr:PT;', 'Ptr:^T;')):
                for text in ('', TEXT):
                    with self.subTest(candidate=candidate, text=text):
                        translated, _ = translate(candidate.replace('procedure Store;', text+'procedure Store;'))
                        for phrase in ('Keep:=42;', 'Ptr:=@Item;', 'with Ptr^ do begin',
                                       'Mirror:=Orig;', 'Item.Mirror:=Keep;'):
                            self.assertIn(phrase, translated)

    def test_extra_storage_must_be_unaliased_direct_unsigned_scalar(self):
        for declaration in (
            'Other:PT;', 'Other,Second:PT;', 'Other:^T;', 'Other:Pointer;',
            'Other:T;', 'Other:array[0..1]of Word;', 'Other:LongInt;',
            'Other:Word absolute Item;', 'Other:Word absolute Ptr;',
            'Other:Word absolute Keep;', 'Other:Word=1;',
        ):
            with self.subTest(declaration=declaration):
                self.assert_rejected(SOURCE.replace('Keep:Word;', 'Keep:Word; '+declaration))
        src = SOURCE.replace('PT=^T;', 'PT=^T; LabelWord=Word;')
        direct = src.replace('Keep:Word;', 'Keep:LabelWord;')
        self.assertIn('Keep:LabelWord;', translate(direct)[0])
        self.assert_rejected(direct.replace('LabelWord=Word;', 'Root=Word; LabelWord=Root;'))

    def test_shadows_and_conflicts_are_case_insensitive(self):
        for name in ('Orig', 'mIRror', 'Byte', 'wORD', 'DWord', 'System', 'Item', 'Ptr',
                     'Store', 'ExtraLocal', 'Keep', 'T', 'PT'):
            with self.subTest(name=name):
                self.assert_rejected(SOURCE.replace('Keep:Word;', f'Keep,{name}:Word;'))
        for declaration in ('var kEeP:Word;', 'const kEeP=1;', 'type TTag=(Empty,kEeP);'):
            with self.subTest(declaration=declaration):
                self.assert_rejected(SOURCE.replace('procedure Store;', declaration+' procedure Store;'))

    def test_scalar_does_not_become_a_with_field(self):
        for action in ('Mirror:=Keep;', 'Keep:=Orig;', 'if Keep=42 then Mirror:=Orig;',
                       'if Orig=255 then Mirror:=Keep;', 'Orig:=Mirror;', 'Store;'):
            with self.subTest(action=action):
                self.assert_rejected(SOURCE.replace('Mirror:=Orig;', action))

    def test_binding_remains_private_and_adjacent(self):
        src = SOURCE.replace('procedure Store;', 'var Other:T; Sink:PT; procedure Store;')
        for action in ('Ptr:=@Other;', 'Ptr:=nil;', 'Sink:=Ptr;', 'Ptr:=Sink;'):
            with self.subTest(action=action):
                self.assert_rejected(src.replace('Mirror:=Orig;', action+' Mirror:=Orig;'))
        for binding in ('Ptr:=@Item; Keep:=0;', 'if Keep=42 then Ptr:=@Item;', 'Ptr:=nil;'):
            with self.subTest(binding=binding):
                self.assert_rejected(src.replace('Ptr:=@Item;', binding))

    def test_formals_and_storage_are_distinct(self):
        for header in ('Store(var Input:Word)', 'Store(Keep:Word)', 'Store(Input:PT)'):
            with self.subTest(header=header):
                self.assert_rejected(SOURCE.replace('procedure Store;', f'procedure {header};'))
        src = SOURCE.replace('procedure Store;\nvar Item:T;', 'var Item:T;\nprocedure Store; var')
        self.assert_rejected(src)
        src = SOURCE.replace('procedure Store;', 'var Keep:Word; procedure Store;')
        translated, _ = translate(src.replace('Keep:Word;\n', 'Other:Word;\n'))
        self.assertIn('Item.Mirror:=Keep;', translated)

    def test_unproven_string_context_stays_guarded(self):
        src = SOURCE.replace('procedure Store;', TEXT+'procedure Store;')
        for bad in (src.replace('Mirror:=Orig;', 'Ptr:=nil;'),
                    src.replace('Keep:Word;', 'Keep:Word; Sink:PT;'),
                    src.replace('Keep:Word;', 'Keep,Mirror:Word;')):
            with self.subTest(source=bad):
                self.assert_rejected(bad, 'MP016', 12, 3)
        self.assert_rejected(src.replace('with Ptr^', 'with Item'), 'MP016', 12, 8)


if __name__ == '__main__':
    unittest.main()
