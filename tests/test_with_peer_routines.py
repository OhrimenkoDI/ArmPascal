"""Only independent, unambiguous scalar peers may accompany a local pointer WITH."""
import unittest

from compat.frontend import CompatibilityError, translate
from test_with_local_ptr import SOURCE as SINGLE


SOURCE = """program PeerProbe;
type T=record Orig:Word;Mirror:Word;end;
     PT=^T;
var Seen:Word;
procedure Other(Value:Word);
begin
  Seen:=Value;
end;
procedure Store(A,B:Word);
var Item:T;
    Ptr:PT;
begin
  Item.Orig:=A;
  Ptr:=@Item;
  with Ptr^ do begin
    Mirror:=Orig;
  end;
  Seen:=Item.Mirror+B;
end;
begin
  Other(10);
  Store(1,2);
end.
"""
PEER = SOURCE[SOURCE.index('procedure Other'):SOURCE.index('procedure Store')]
SWAPPED = SOURCE.replace(PEER, '').replace('begin\n  Other(10);', PEER+'begin\n  Other(10);')
TEXT = 'TText=record Head:string[4];end;\n'


class PeerRoutineWithTests(unittest.TestCase):
    def assert_rejected(self, source, code='MP021'):
        with self.assertRaises(CompatibilityError) as caught:
            translate(source, 'PeerProbe.mpas')
        diagnostic = caught.exception
        index = source.index('with Ptr^')
        line = source.count('\n', 0, index) + 1
        self.assertEqual((diagnostic.code, diagnostic.line, diagnostic.column),
                         (code, line, 11 if code == 'MP021' else 3))

    def test_previously_rejected_empty_peer(self):
        src = SINGLE.replace('procedure Store;', 'procedure Another; begin end; procedure Store;')
        generated, _ = translate(src)
        self.assertIn('procedure Another; begin end;', generated)
        self.assertIn('with Ptr^ do begin', generated)

    def test_both_declaration_orders(self):
        for src in (SOURCE, SWAPPED):
            for pointer in (src, src.replace('PT=^T;', '').replace('Ptr:PT;', 'Ptr:^T;')):
                for text in ('',TEXT):
                    with self.subTest(source=pointer, text=text):
                        generated, _ = translate(pointer.replace('var Seen:', text+'var Seen:'))
                        for phrase in ('Seen:=Value;', 'Ptr:=@Item;', 'with Ptr^ do begin',
                                       'Mirror:=Orig;', 'Seen:=Item.Mirror+B;'):
                            self.assertIn(phrase, generated)

    def test_scalar_peers_on_both_sides(self):
        src = SOURCE.replace('begin\n  Other(10);',
                             'procedure Tail(X,Y:Word); var L,H:Word; begin L:=X; H:=Y; Seen:=L; end;\n'
                             'begin\n  Other(10); Tail(4,5);')
        generated, _ = translate(src)
        self.assertIn('Tail(4,5);', generated)
        self.assertIn('Mirror:=Orig;', generated)

    def test_ambiguous_names_in_either_order(self):
        for src in (SOURCE, SWAPPED):
            for name in ('a', 'B'):
                self.assert_rejected(src.replace('Other(Value:Word);', f'Other(Value,{name}:Word);'))
                self.assert_rejected(src.replace('Other(Value:Word);', f'Other(Value:Word); var {name},Value:Word;'))
            for name in ('iTem', 'Ptr', 'oRig', 'MIRROR', 'Word', 'System', 'PT', 'T', 'Store'):
                for header in (f'Other(Value,{name}:Word);', f'Other(Value:Word); var {name}:Word;'):
                    with self.subTest(source=src, header=header):
                        self.assert_rejected(src.replace('Other(Value:Word);', header))
            self.assert_rejected(src.replace('procedure Other', 'procedure Store'))

    def test_peer_must_not_add_references_or_alias_storage(self):
        for src in (SOURCE, SWAPPED):
            for header in ('Other(var Value:Word);', 'Other(Value:Word; var Saved:Word);',
                           'Other(const Value:Word);', 'Other(out Value:Word);',
                           'Other(Value:PT);', 'Other(Value:Word); var Sink:PT;',
                           'Other(Value:Word); var Hold:T;', 'Other(Value:Word); var Sink:^T;',
                           'Other(Value:Word); var Spare:Word absolute Seen;'):
                with self.subTest(header=header, source=src):
                    self.assert_rejected(src.replace('Other(Value:Word);', header))
        src = SOURCE.replace('Other(Value:Word);', 'Other(var Value:Word);')
        self.assert_rejected(src.replace('Other(10);', 'Other(Seen);'))

    def test_binding_and_with_must_share_one_owner(self):
        for src in (SOURCE, SWAPPED):
            for old, new in (('Ptr:=@Item;', 'if A=1 then Ptr:=@Item;'),
                             ('Ptr:=@Item;', 'Ptr:=@Item; Other(1);'),
                             ('Mirror:=Orig;', 'Ptr:=nil;'), ('Mirror:=Orig;', 'Other(A);'),
                             ('Mirror:=Orig;', 'Mirror:=Value;'),
                             ('Seen:=Value;', 'Seen:=Item.Mirror;')):
                with self.subTest(old=old, replacement=new, source=src):
                    self.assert_rejected(src.replace(old,new))
        src = SOURCE.replace('var Seen:Word;', 'var Seen:Word; Spare:T; Sink:PT;')
        for action in ('Ptr:=@Spare;', 'Sink:=Ptr;', 'Ptr:=Sink;'):
            with self.subTest(action=action):
                self.assert_rejected(src.replace('Mirror:=Orig;', action))
        moved = SOURCE.replace('var Item:T;', 'var Temp:T;').replace('Other(Value:Word);',
                                                                        'Other(Value:Word); var Item:T;')
        self.assert_rejected(moved)

    def test_no_unverified_calls_nested_or_forward_bodies(self):
        self.assert_rejected(SOURCE.replace('Item.Orig:=A;', 'Item.Orig:=A; Other(Item.Orig);'))
        self.assert_rejected(SWAPPED.replace('Seen:=Value;', 'Store(Value,Value);'))
        self.assert_rejected(SOURCE.replace('Ptr:PT;', 'Ptr:PT; procedure Nested; begin end;'))
        self.assert_rejected(SOURCE.replace(PEER, 'procedure Other(Value:Word); forward;\n'))

    def test_string_guard_still_precedes_unproven_pointer(self):
        for src in (SOURCE, SWAPPED):
            source = src.replace('var Seen:', TEXT+'var Seen:')
            for bad in (source.replace('Value:Word', 'var Value:Word'),
                        source.replace('Mirror:=Orig;', 'Ptr:=nil;'),
                        source.replace('Value:Word', 'Value,Orig:Word')):
                with self.subTest(source=bad):
                    self.assert_rejected(bad, 'MP016')


if __name__ == '__main__':
    unittest.main()
