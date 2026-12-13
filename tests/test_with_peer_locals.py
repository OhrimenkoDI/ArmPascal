"""One direct unsigned local per independent procedure may reuse a name."""
import unittest

from compat.frontend import CompatibilityError, translate


SOURCE = """program PeerLocals;
type T=record Orig:Word;Mirror:Word;end;
     PT=^T;
var Seen:Word;
procedure Other(Value:Byte);
var Scratch:Byte;
begin
  Scratch:=Value;
  Seen:=Scratch;
end;
procedure Store(A,B:Word);
var Item:T;
    Scratch:Word;
    Ptr:PT;
begin
  Scratch:=B;
  Item.Orig:=A;
  Ptr:=@Item;
  with Ptr^ do begin
    Mirror:=Orig;
  end;
  Seen:=Item.Mirror+Scratch;
end;
begin
  Other(10);
  Store(1,2);
end.
"""
PEER = SOURCE[SOURCE.index('procedure Other'):SOURCE.index('procedure Store')]
SWAPPED = SOURCE.replace(PEER, '').replace('begin\n  Other(10);', PEER+'begin\n  Other(10);')
TEXT = 'TText=record Head:string[4];end;\n'


class PeerLocalWithTests(unittest.TestCase):
    def assert_rejected(self, source, code='MP021'):
        with self.assertRaises(CompatibilityError) as caught:
            translate(source, 'PeerLocals.mpas')
        diagnostic = caught.exception
        line = source.count('\n',0,source.index('with Ptr^'))+1
        self.assertEqual((diagnostic.code, diagnostic.line, diagnostic.column),
                         (code,line,11 if code=='MP021' else 3))

    def test_equal_or_different_types_in_both_orders(self):
        for src in (SOURCE, SWAPPED):
            for pointer in (src, src.replace('PT=^T;', '').replace('Ptr:PT;', 'Ptr:^T;')):
                for text in ('',TEXT):
                    for kind in ('Byte','Word','DWord'):
                        candidate = pointer.replace('var Seen:Word;', text+'var Seen:DWord;')
                        candidate = candidate.replace('Scratch:Byte;', f'sCrAtCh:{kind};')
                        with self.subTest(candidate=candidate):
                            generated, _ = translate(candidate)
                            self.assertIn(f'sCrAtCh:{kind};', generated)
                            self.assertIn('Scratch:Word;', generated)
                            self.assertIn('with Ptr^ do begin', generated)
                            self.assertIn('Seen:=Item.Mirror+Scratch;', generated)

    def test_two_groups_and_three_independent_owners(self):
        src = SOURCE.replace('Scratch:Byte;', 'Temp,Scratch:Byte;')
        src = src.replace('Scratch:Word;', 'Scratch,Temp:Word;')
        src = src.replace('begin\n  Other(10);',
                          'procedure Tail; var TEMP,sCRatch:DWord; begin Temp:=3; Scratch:=Temp; end;\n'
                          'begin\n  Tail; Other(10);')
        generated, _ = translate(src)
        self.assertIn('TEMP,sCRatch:DWord;', generated)
        self.assertIn('Mirror:=Orig;', generated)

    def test_duplicate_in_one_owner(self):
        for src in (SOURCE, SWAPPED):
            for old in ('Scratch:Word;', 'Scratch:Byte;'):
                for new in ('Scratch,sCRatch:Word;', old+' SCRATCH:Byte;'):
                    with self.subTest(source=src, old=old, new=new):
                        self.assert_rejected(src.replace(old,new))

    def test_nonlocal_name_conflicts(self):
        for global_ in ('var Scratch:Word;', 'const Scratch=1;', 'type TTag=(Empty,Scratch);',
                        'type TFoo=record Scratch:Byte;end;', 'type Scratch=Word;'):
            with self.subTest(declaration=global_):
                self.assert_rejected(SOURCE.replace('var Seen:', global_+' var Seen:'))
        for name in ('PeerLocals','Store','Other','Item','Ptr','Orig','Mirror','Byte','Word',
                     'DWord','System','T','PT','Seen','Value','B'):
            with self.subTest(name=name):
                self.assert_rejected(SOURCE.replace('Scratch',name))

    def test_only_direct_scalar_local_storage(self):
        for declaration in ('Scratch:PT;', 'Scratch:^T;', 'Scratch:T;', 'Scratch:Pointer;',
                            'Scratch:Word absolute Seen;', 'Scratch:array[1..3]of Word;',
                            'Scratch:Word=1;', 'Scratch:LongInt;'):
            with self.subTest(declaration=declaration):
                self.assert_rejected(SOURCE.replace('Scratch:Byte;',declaration))
        for mode in ('constref ', 'var ', 'out ', 'const '):
            src = SOURCE.replace('Other(Value:Byte);\nvar Scratch:Byte;',
                                 f'Other({mode}Scratch:Word);')
            src = src.replace('Scratch:=Value;', '').replace('Other(10);','Other(Seen);')
            with self.subTest(mode=mode):
                self.assert_rejected(src)

    def test_no_borrowing_by_main_or_third_routine(self):
        self.assert_rejected(SOURCE.replace('  Other(10);', '  Seen:=Scratch; Other(10);'))
        src = SOURCE.replace('begin\n  Other(10);',
                             'procedure Tail; begin Seen:=Scratch; end;\nbegin\n  Tail; Other(10);')
        self.assert_rejected(src)

    def test_no_new_access_in_with_or_change_of_address(self):
        src = SOURCE.replace('var Seen:Word;', 'var Seen:Word; Spare:T; Sink:PT;')
        for action in ('Mirror:=Scratch;', 'Scratch:=Orig;', 'if Scratch=1 then Mirror:=Orig;',
                       'Ptr:=@Spare;', 'Sink:=Ptr;', 'Ptr:=Sink;', 'Ptr:=nil;', 'Other(1);'):
            with self.subTest(action=action):
                self.assert_rejected(src.replace('Mirror:=Orig;', action))
        self.assert_rejected(src.replace('Ptr:=@Item;', 'Ptr:=@Item; Scratch:=0;'))

    def test_string_context_stays_guarded(self):
        for src in (SOURCE, SWAPPED):
            src = src.replace('var Seen:',TEXT+'var Seen:')
            for bad in (src.replace('Mirror:=Orig;', 'Ptr:=nil;'),
                        src.replace('Scratch:Byte;', 'Scratch:PT;'),
                        src.replace('Scratch:Byte;', 'Scratch,SCRATCH:Byte;'),
                        src.replace('Scratch','Mirror')):
                with self.subTest(source=bad):
                    self.assert_rejected(bad,'MP016')


if __name__ == '__main__':
    unittest.main()
