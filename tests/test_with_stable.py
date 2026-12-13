import unittest
from pathlib import Path
from compat.frontend import translate, CompatibilityError


SOURCE = """program FixedPtr;
type T=record Orig:Byte;Mirror:Word;end;
     PT=^T;
var Item:T;
    Ptr:PT;
begin
  Ptr:=@Item;
  with Ptr^ do begin
    Orig:=255;
    Mirror:=Orig;
  end;
end.
"""


class WithStableTests(unittest.TestCase):
    def test_direct_and_named_pointer(self):
        for src in (SOURCE, SOURCE.replace('PT=^T;', '').replace('Ptr:PT;', 'Ptr:^T;')):
            for extra in ('', 'TText=record Head:string[4];end;'):
                with self.subTest(source=src, extra=extra):
                    generated, _ = translate(src.replace('var Item', extra+'var Item'))
                    self.assertIn('with Ptr^ do begin', generated)
                    self.assertIn('Mirror:=Orig;', generated)

    def test_unproven_binding_and_unsafe_body(self):
        for before, after in (
            ('Ptr:=@Item;', ''), ('Ptr:=@Item;', 'Ptr:=nil;'),
            ('Ptr:=@Item;', 'if True then Ptr:=@Item;'),
            ('Ptr:=@Item;', 'Ptr:=@Item; Ptr:=@Item;'),
            ('Ptr:PT;', 'Ptr:PT; AliasPtr:^T;'),
            ('Ptr:PT;', 'Ptr:PT; Orig:Byte;'),
            ('Ptr:PT;', 'Ptr:PT; AliasPtr:PT absolute Ptr;'),
            ('PT=^T;', 'PT=^Word;'),
            ('Orig:=255;', 'Orig:=256;'),
            ('Orig:=255;', 'Orig:=Mirror;'),
            ('Orig:=255;', 'Ptr:=nil;'),
            ('Orig:=255;', 'AliasPtr:=Ptr;'),
            ('Orig:=255;', 'ResetPointer;'),
        ):
            with self.subTest(after=after), self.assertRaisesRegex(CompatibilityError, 'MP021'):
                translate(SOURCE.replace(before, after))

    def test_packed_pointer_guard_precedes_with(self):
        with self.assertRaisesRegex(CompatibilityError, 'MP020'):
            translate(SOURCE.replace('T=record', 'T=packed record'))

    def test_rebinding_fixture(self):
        probe = Path(__file__).parent/'fixtures/WithScalarProbe.mpas'
        with self.assertRaises(CompatibilityError) as caught:
            translate(probe.read_text(encoding='ascii'))
        self.assertEqual((caught.exception.code, caught.exception.line), ('MP021', 25))


if __name__ == '__main__':
    unittest.main()
