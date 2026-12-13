"""Scalar locals and value parameters with independent lexical owners."""
import unittest

from compat.frontend import CompatibilityError, translate
from test_with_peer_locals import SOURCE as LOCALS
from test_with_peer_params import SOURCE as PARAMS
from test_with_peer_routines import SOURCE as ROUTINES, SWAPPED as REVERSED


SOURCE = """program PeerRoles;
type T=record Orig:Word;Mirror:Word;end;
     PT=^T;
var Seen:DWord;
procedure Other(Input:Byte);
var Value:Byte;
begin
  Value:=Input;
  Seen:=Value;
end;
procedure Store(Value,Delta:Word);
var Item:T;
    Ptr:PT;
begin
  Item.Orig:=Value;
  Ptr:=@Item;
  with Ptr^ do begin
    Mirror:=Orig;
  end;
  Seen:=Item.Mirror+Delta;
end;
begin
  Other(10);
  Store(1,2);
end.

"""
PEER = SOURCE[SOURCE.index('procedure Other'):SOURCE.index('procedure Store')]
SWAPPED = SOURCE.replace(PEER, '').replace('begin\n  Other(10);', PEER+'begin\n  Other(10);')
TEXT = 'TText=record Head:string[4];end;\n'


class PeerRoleWithTests(unittest.TestCase):
    def assert_rejected(self, source, code='MP021'):
        with self.assertRaises(CompatibilityError) as caught:
            translate(source, 'PeerRoles.mpas')
        diagnostic = caught.exception
        line = source.count('\n',0,source.index('with Ptr^'))+1
        self.assertEqual((diagnostic.code, diagnostic.line, diagnostic.column),
                         (code,line,11 if code=='MP021' else 3))

    def test_independent_names_formerly_rejected(self):
        old = LOCALS.replace('Other(Value:Byte);\nvar Scratch:Byte;', 'Other(Scratch:Word);')
        examples = [old.replace('Scratch:=Value;', '').replace('Other(10);','Other(Seen);'),
                    PARAMS.replace('Other(Value:Byte);','Other(A:Byte); var Value:Byte;')]
        for src in (ROUTINES, REVERSED):
            for name in ('a','B'):
                examples.append(src.replace('Other(Value:Word);',f'Other(Value:Word); var {name}:Word;'))
        for source in examples:
            with self.subTest(source=source):
                generated, _ = translate(source)
                self.assertIn('with Ptr^ do begin', generated)

    def test_distinct_owners_and_sizes(self):
        for src in (SOURCE, SWAPPED):
            for pointer in (src, src.replace('PT=^T;', '').replace('Ptr:PT;', 'Ptr:^T;')):
                for text in ('',TEXT):
                    for kind in ('Byte','Word','DWord'):
                        candidate = pointer.replace('var Seen:', text+'var Seen:')
                        candidate = candidate.replace('var Value:Byte;', f'var vALue:{kind};')
                        with self.subTest(candidate=candidate):
                            generated, _ = translate(candidate)
                            self.assertIn(f'var vALue:{kind};', generated)
                            self.assertIn('Store(Value,Delta:Word)', generated)
                            self.assertIn('with Ptr^ do begin', generated)

    def test_three_distinct_owners(self):
        src = SOURCE.replace('Input','Delta').replace('var Value:Byte;', 'var Temp,Value:Byte;')
        src = src.replace('begin\n  Other(10);',
                          'procedure Tail(Temp,VALUE:DWord); begin Seen:=Value; end;\n'
                          'begin\n  Tail(4,5); Other(10);')
        self.assertIn('Tail(Temp,VALUE:DWord)',translate(src)[0])
        self.assert_rejected(src.replace('Tail(4,5)', 'Tail(4)'))
        self.assert_rejected(src.replace('Temp,VALUE:DWord','Temp,VALUE,Value:DWord')
                                .replace('Tail(4,5)', 'Tail(4,5,6)'))

    def test_correct_calls_required_for_both_roles(self):
        for src in (SOURCE, SWAPPED):
            for call in ('Other;', 'Other();', 'Other(1,2);', 'Other(10); OTHER(1,2);',
                         'Other(,10);', 'Other(10,);', 'Other(1); Store(1);',
                         'Other(1); Store(1,2,3);', 'Store(1,,2);'):
                with self.subTest(source=src,call=call):
                    self.assert_rejected(src.replace('Other(10);',call))

    def test_no_argument_peer(self):
        base = SOURCE.replace('Other(Input:Byte);','Other;').replace('Value:=Input;', 'Value:=7;')
        for call in ('Other;', 'Other();', 'if Seen=0 then Other else Other();'):
            with self.subTest(call=call):
                self.assertIn(call,translate(base.replace('Other(10);',call))[0])
        for call in ('Other(1);','Other(,);','Other(1,);','Other(,1);','Other()();'):
            with self.subTest(call=call):
                self.assert_rejected(base.replace('Other(10);',call))

    def test_no_shadow_or_alias(self):
        for declaration in ('var Value:Word;', 'const Value=1;', 'type TTag=(Empty,Value);',
                            'type TExtra=record Value:Byte;end;', 'type Value=Word;'):
            with self.subTest(declaration=declaration):
                self.assert_rejected(SOURCE.replace('var Seen:',declaration+' var Seen:'))
        for name in ('PeerRoles','Store','Other','Item','Ptr','Orig','Mirror','Byte','Word',
                     'DWord','System','T','PT','Seen','Delta','Input'):
            with self.subTest(name=name):
                self.assert_rejected(SOURCE.replace('Value',name))
        for declaration in ('Value,VALUE:Word;', 'Value:Word; Value:Word;', 'Value:PT;',
                            'Value:Word absolute Seen;', 'Value:LongInt;', 'Value:Pointer;'):
            with self.subTest(declaration=declaration):
                self.assert_rejected(SOURCE.replace('Value:Byte;',declaration))

    def test_value_only_and_own_scope(self):
        for mode in ('var ', 'out ', 'const ', 'constref '):
            for formal in ('Input:Byte','Value,Delta:Word'):
                with self.subTest(mode=mode,formal=formal):
                    self.assert_rejected(SOURCE.replace(formal,mode+formal))
        self.assert_rejected(SOURCE.replace('  Other(10);','  Other(Value);'))
        self.assert_rejected(SOURCE.replace('begin\n  Other(10);',
                             'procedure Tail; begin Seen:=VALUE; end;\nbegin\n  Tail; Other(10);'))
        self.assert_rejected(SOURCE.replace('Seen:=Value;', 'Store(Value,Value);'))
        self.assert_rejected(SOURCE.replace('Item.Orig:=Value;', 'Other(Value);'))

    def test_pointer_and_field_guards(self):
        for text in ('',TEXT):
            src = SOURCE.replace('var Seen:DWord;', text+'var Seen:DWord; Spare:T; Sink:PT;')
            for action in ('Mirror:=Value;', 'Value:=Orig;', 'if Value=1 then Mirror:=Orig;',
                           'Ptr:=@Spare;', 'Sink:=Ptr;', 'Ptr:=Sink;', 'Ptr:=nil;', 'Other(1);'):
                with self.subTest(action=action,text=text):
                    self.assert_rejected(src.replace('Mirror:=Orig;', action),'MP016' if text else 'MP021')


if __name__ == '__main__':
    unittest.main()
