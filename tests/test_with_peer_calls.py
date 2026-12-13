"""Only direct, fully checked scalar copy calls may surround a private WITH."""
import unittest

from compat.frontend import CompatibilityError, translate
from test_with_peer_routines import SOURCE as PREVIOUS


SOURCE = """program PeerCalls;
type T=record Orig:Word;Mirror:Word;end;
     PT=^T;
var Seen:Word;
procedure Save(Value:Word);
begin
  Seen:=Value;
end;
procedure Store(A,B:Word);
var Item:T;
    Ptr:PT;
begin
  Item.Orig:=A;
  Save(B);
  Ptr:=@Item;
  with Ptr^ do begin
    Mirror:=Orig;
  end;
  Save(A);
  Seen:=Seen+Item.Mirror;
end;
begin
  Store(1,2);
end.
"""
HELPER = SOURCE[SOURCE.index('procedure Save'):SOURCE.index('procedure Store')]
TEXT = 'TText=record Head:string[4];end;\n'


class PeerCallWithTests(unittest.TestCase):
    def assert_rejected(self, source, code='MP021'):
        with self.assertRaises(CompatibilityError) as caught:
            translate(source, 'PeerCalls.mpas')
        diagnostic = caught.exception
        line = source.count('\n',0,source.index('with Ptr^'))+1
        self.assertEqual((diagnostic.code, diagnostic.line, diagnostic.column),
                         (code,line,11 if code=='MP021' else 3))

    def test_original_declared_peer(self):
        src = PREVIOUS.replace('Item.Orig:=A;', 'Other(B); Item.Orig:=A;')
        generated, _ = translate(src)
        self.assertIn('Other(B); Item.Orig:=A;', generated)
        self.assertIn('with Ptr^ do begin', generated)

    def test_before_after_and_both(self):
        for src in (SOURCE,SOURCE.replace('  Save(B);\n',''),SOURCE.replace('  Save(A);\n','')):
            for pointer in (src, src.replace('PT=^T;', '').replace('Ptr:PT;', 'Ptr:^T;')):
                for text in ('',TEXT):
                    for kind in ('Byte','Word','DWord'):
                        candidate = pointer.replace('var Seen:', text+'var Seen:').replace('Word',kind)
                        with self.subTest(candidate=candidate):
                            generated, _ = translate(candidate)
                            self.assertIn('with Ptr^ do begin', generated)
                            self.assertEqual(generated.count('Save('),src.count('Save('))

    def test_grouped_parameters_reordered_sinks(self):
        src = SOURCE.replace('var Seen:Word;', 'var Seen:Word; Next:Word;')
        src = src.replace('Value:Word','Value,Extra:Word').replace('Seen:=Value;', 'Next:=Extra; Seen:=Value;')
        src = src.replace('Save(B);','sAve(B,A);').replace('Save(A);','Save(A,B);')
        self.assertIn('sAve(B,A);',translate(src)[0])
        for bad in ('Next:=Value; Seen:=Value;', 'Next:=Extra; Next:=Value;', 'Next:=Extra;'):
            with self.subTest(bad=bad):
                self.assert_rejected(src.replace('Next:=Extra; Seen:=Value;',bad))

    def test_exact_value_arguments(self):
        for call in ('Save;', 'Save();', 'Save(B,A);', 'Save(,B);', 'Save(B,);', 'Save(B+1);',
                     'Save(7);', 'Save(Seen);', 'Save(Item.Orig);', 'Save(Ptr);', 'Save(@Item);',
                     'Save(Item);', 'Save(Unknown);', 'Save(Value);', 'Save(Save(B));', 'Seen:=Save(B);'):
            with self.subTest(call=call):
                self.assert_rejected(SOURCE.replace('Save(B);',call))
        self.assert_rejected(SOURCE.replace('Store(1,2);','Store(1);'))
        self.assert_rejected(SOURCE.replace('Store(1,2);','Save(); Store(1,2);'))
        for kind in ('Byte','DWord'):
            self.assert_rejected(SOURCE.replace('A,B:Word',f'A,B:{kind}'))
            self.assert_rejected(SOURCE.replace('Seen:Word',f'Seen:{kind}'))
        local = SOURCE.replace('var Item:T;', 'var Keep:Word; Item:T;')
        self.assert_rejected(local.replace('Save(B);','Keep:=B; Save(Keep);'))

    def test_forbidden_helpers_and_aliases(self):
        for mode in ('var ', 'out ', 'const ', 'constref '):
            self.assert_rejected(SOURCE.replace('Value:Word',mode+'Value:Word'))
        for body in ('Item.Orig:=Value;', 'Ptr:=nil;', 'Seen:=Value+1;', 'Seen:=Seen;',
                     'Value:=Seen;', 'Save(Value);', 'Seen:=Value; Save(Value);',
                     'Seen:=Value; Store(Value,Value);', 'Seen:=Value; Ptr:=@Item;'):
            with self.subTest(body=body):
                self.assert_rejected(SOURCE.replace('Seen:=Value;',body))
        self.assert_rejected(SOURCE.replace('var Seen:Word;','var Seen:Word absolute $20000000;'))
        self.assert_rejected(SOURCE.replace('Value:Word);','Value:Word); var Seen:Word;'))
        self.assert_rejected(SOURCE.replace('Value:Word);','Value:Word); var Extra:Word;'))
        self.assert_rejected(SOURCE.replace('var Seen:Word;', 'var Seen:Word; AliasPtr:PT;')
                             .replace('Save(A);','AliasPtr:=Ptr; Save(A);'))

    def test_no_chain_recursion_or_forward_call(self):
        leaf = 'procedure Relay(V:Word); begin Seen:=V; end;\n'
        src = SOURCE.replace(HELPER,leaf+HELPER)
        self.assert_rejected(src.replace('Seen:=Value;', 'Relay(Value);'))
        self.assert_rejected(src.replace('Seen:=V;', 'Save(V);'))
        self.assert_rejected(SOURCE.replace('Save(B);','Store(A,B); Save(B);'))
        self.assert_rejected(SOURCE.replace(HELPER,'').replace('begin\n  Store(1,2);',HELPER+'begin\n  Store(1,2);'))
        self.assert_rejected(SOURCE.replace(HELPER, 'procedure Save(Value:Word); forward;\n'+HELPER))

    def test_with_body_and_binding_remain_closed(self):
        for text in ('',TEXT):
            src = SOURCE.replace('var Seen:',text+'var Seen:')
            for bad in (src.replace('Mirror:=Orig;', 'Save(A); Mirror:=Orig;'),
                        src.replace('Ptr:=@Item;', 'Ptr:=@Item; Save(A);'),
                        src.replace('Save(A);', 'Ptr:=nil; Save(A);'),
                        src.replace('Seen:=Value;', 'Seen:=Ptr^.Orig;')):
                with self.subTest(bad=bad):
                    self.assert_rejected(bad,'MP016' if text else 'MP021')


if __name__ == '__main__':
    unittest.main()
