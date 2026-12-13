import unittest

from compat.frontend import translate, CompatibilityError


SOURCE = """program LocalPtr;
type T=record Orig:Byte;Mirror:Word;end;
     PT=^T;
procedure Store;
var Item:T;
    Ptr:PT;
begin
  Ptr:=@Item;
  with Ptr^ do begin
    Orig:=255;
    Mirror:=Orig;
  end;
end;
begin
  Store;
end.
"""
TEXT = 'TText=record Head:string[4];end;\n'


class LocalPtrWithTests(unittest.TestCase):
    def test_local_pointer_preserves_the_original_target(self):
        for source in (
            SOURCE,
            SOURCE.replace('PT=^T;', '').replace('Ptr:PT;', 'Ptr:^T;'),
            SOURCE.replace('Item:T;\n    Ptr:PT;', 'Ptr:PT; Item:T;'),
            SOURCE.replace('procedure Store;', 'procedure Store(A:Byte;B:Word;C:DWord);')
                  .replace('  Store;', '  Store(1,2,3);'),
        ):
            for extra in ('', TEXT):
                with self.subTest(source=source, extra=extra):
                    translated, _ = translate(source.replace('procedure', extra+'procedure'))
                    self.assertIn('Ptr:=@Item;', translated)
                    self.assertIn('with Ptr^ do begin', translated)
                    self.assertIn('Mirror:=Orig;', translated)

    def test_nonlocal_and_ambiguous_names(self):
        for before, after in (
            ('procedure Store;\nvar Item:T;', 'var Item:T; procedure Store; var'),
            ('procedure Store;\nvar Item:T;\n    Ptr:PT;', 'var Ptr:PT; procedure Store; var Item:T;'),
            ('procedure Store;\nvar Item:T;', 'procedure Store(var Item:T); var'),
            ('procedure Store;\nvar Item:T;\n    Ptr:PT;', 'procedure Store(var Ptr:PT); var Item:T;'),
            ('procedure Store;', 'procedure Store(var Ref:Word);'),
            ('procedure Store;', 'procedure Store(Orig:Byte);'),
            ('procedure Store;', 'var Item:T; procedure Store;'),
            ('procedure Store;', 'var Mirror:Word; procedure Store;'),
            ('procedure Store;', 'procedure Another(var X:Word); begin end; procedure Store;'),
            ('Ptr:PT;', 'Ptr:PT; procedure Inner; begin end;'),
            ('Ptr:PT;', 'Ptr:PT; AliasPtr:PT absolute Ptr;'),
            ('Ptr:PT;', 'Ptr:PT; AliasPtr:PT;'),
            ('PT=^T;', 'PT=^Word;'),
        ):
            with self.subTest(case=after), self.assertRaisesRegex(CompatibilityError, 'MP021'):
                translate(SOURCE.replace(before, after))

    def test_binding_and_body_must_be_proven(self):
        for before, after in (
            ('Ptr:=@Item;', 'if True then Ptr:=@Item;'),
            ('Ptr:=@Item;', 'Ptr:=@Item; Store;'),
            ('Ptr:=@Item;', 'Ptr:=nil;'),
            ('Orig:=255;', 'Ptr:=@Item;'),
            ('Orig:=255;', 'Ptr:=nil;'),
            ('Orig:=255;', 'Store;'),
            ('Orig:=255;', 'Orig:=Mirror;'),
            ('Orig:=255;', 'Orig:=256;'),
            ('Orig:=255;', 'Orig:=Unknown;'),
        ):
            src = SOURCE.replace(before, after)
            with self.subTest(case=after), self.assertRaises(CompatibilityError) as caught:
                translate(src, 'LocalPtr.mpas')
            self.assertEqual((caught.exception.code, caught.exception.line, caught.exception.column),
                             ('MP021', 9, 11))

    def test_rebinding_and_alias_escape(self):
        src = SOURCE.replace('procedure Store;', 'var Other:T; Sink:PT; procedure Store;')
        for action in ('Ptr:=@Other;', 'Sink:=Ptr;', 'Ptr:=Sink;'):
            with self.subTest(action=action), self.assertRaisesRegex(CompatibilityError, 'MP021'):
                translate(src.replace('Mirror:=Orig;', action+' Mirror:=Orig;'))

    def test_parameter_cannot_stand_in_for_private_storage(self):
        instance = SOURCE.replace('procedure Store;\nvar Item:T;',
                                  'var Other:T; procedure Store(var Item:T); var')
        pointer = SOURCE.replace('procedure Store;\nvar Item:T;\n    Ptr:PT;',
                                 'var Other:PT; procedure Store(var Ptr:PT); var Item:T;')
        for src in (instance, pointer):
            with self.subTest(source=src), self.assertRaisesRegex(CompatibilityError, 'MP021'):
                translate(src.replace('  Store;', '  Store(Other);'))

    def test_binding_must_stay_inside_its_routine(self):
        src = SOURCE.replace('begin\n  Ptr:=', 'begin end;\nbegin\n  Ptr:=')
        src = src.replace('end;\nbegin\n  Store;', '')
        with self.assertRaisesRegex(CompatibilityError, 'MP021'):
            translate(src)

    def test_no_relaxation_for_plain_local_with_or_unproven_string_context(self):
        src = SOURCE.replace('procedure', TEXT+'procedure')
        for bad in (src.replace('with Ptr^', 'with Item'), src.replace('Orig:=255;', 'Ptr:=nil;')):
            with self.subTest(case=bad), self.assertRaisesRegex(CompatibilityError, 'MP016'):
                translate(bad)


if __name__ == '__main__':
    unittest.main()
