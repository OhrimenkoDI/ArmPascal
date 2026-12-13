"""Value parameters with separate lexical owners around a local pointer WITH."""
import unittest

from compat.frontend import CompatibilityError, translate


SOURCE = """program PeerParams;
type T=record Orig:Word;Mirror:Word;end;
     PT=^T;
var Seen:DWord;
procedure Other(Value:Byte);
begin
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


class PeerParameterWithTests(unittest.TestCase):
    def assert_rejected(self, source, code='MP021'):
        with self.assertRaises(CompatibilityError) as caught:
            translate(source, 'PeerParams.mpas')
        diagnostic = caught.exception
        line = source.count('\n',0,source.index('with Ptr^'))+1
        self.assertEqual((diagnostic.code, diagnostic.line, diagnostic.column),
                         (code,line,11 if code=='MP021' else 3))

    def test_types_order_and_grouped_declarations(self):
        for src in (SOURCE, SWAPPED):
            for pointer in (src, src.replace('PT=^T;', '').replace('Ptr:PT;', 'Ptr:^T;')):
                for text in ('',TEXT):
                    for kind in ('Byte','Word','DWord'):
                        candidate = pointer.replace('var Seen:', text+'var Seen:')
                        candidate = candidate.replace('Value:Byte', f'vALue:{kind}')
                        with self.subTest(candidate=candidate):
                            generated, _ = translate(candidate)
                            self.assertIn(f'Other(vALue:{kind})', generated)
                            self.assertIn('Store(Value,Delta:Word)', generated)
                            self.assertIn('with Ptr^ do begin', generated)
                            self.assertIn('Seen:=Item.Mirror+Delta;', generated)

    def test_three_procedures_and_group_arity(self):
        src = SOURCE.replace('Other(Value:Byte)', 'Other(Delta,Value:Byte)')
        src = src.replace('begin\n  Other(10);',
                          'procedure Tail(vAlUe:DWord); begin Seen:=Value; end;\n'
                          'begin\n  Tail(4); Other(10,20); Other(1,(2+3));')
        generated, _ = translate(src.replace('Store(1,2)', 'Store((1+2),(3+4))'))
        self.assertIn('Tail(vAlUe:DWord)', generated)
        self.assert_rejected(src.replace('Other(10,20)', 'Other(10)'))
        self.assert_rejected(src.replace('Tail(4)', 'Tail(4,5)'))

    def test_shared_local_and_parameter_are_distinct(self):
        src = SOURCE.replace('Other(Value:Byte);','Other(Value:Byte); var Scratch:Byte;')
        src = src.replace('Seen:=Value;', 'Scratch:=Value; Seen:=Scratch;')
        src = src.replace('var Item:T;', 'var Item:T; Scratch:Word;')
        src = src.replace('Item.Orig:=Value;', 'Scratch:=Value; Item.Orig:=Scratch;')
        generated, _ = translate(src)
        self.assertIn('Scratch:=Value; Item.Orig:=Scratch;', generated)
        self.assertIn('Scratch:=Value; Seen:=Scratch;', generated)
        self.assert_rejected(src.replace('Scratch:Byte;', 'Value:Byte;'))

    def test_every_call_must_match(self):
        for src in (SOURCE, SWAPPED):
            for call in ('Other;', 'Other();', 'Other(1,2);', 'Other(10); OTHER(1,2);',
                         'Other(,10);', 'Other(10,);', 'Other(1); Store(1);',
                         'Other(1); Store(1,2,3);', 'Store(1,,2);', 'Store((1+2));'):
                with self.subTest(source=src,call=call):
                    self.assert_rejected(src.replace('Other(10);',call))

    def test_no_shadow_in_one_procedure(self):
        for declaration in ('var Value:Word;', 'const Value=1;', 'type TTag=(Empty,Value);',
                            'type TExtra=record Value:Byte;end;', 'type Value=Word;'):
            with self.subTest(declaration=declaration):
                self.assert_rejected(SOURCE.replace('var Seen:',declaration+' var Seen:'))
        for name in ('PeerParams','Store','Other','Item','Ptr','Orig','Mirror','Byte','Word',
                     'DWord','System','T','PT','Seen','Delta'):
            with self.subTest(name=name):
                self.assert_rejected(SOURCE.replace('Value',name))
        for decl in ('Other(A:Byte); var Value,a:Byte;', 'Other(Value:Byte); var VALUE:Word;',
                     'Other(Value,VALUE:Word);', 'Other(Value:Byte;Value:Word);'):
            with self.subTest(decl=decl):
                self.assert_rejected(SOURCE.replace('Other(Value:Byte);',decl))

    def test_value_only(self):
        for mode in ('var ', 'out ', 'const ', 'constref '):
            for formal in ('Value:Byte','Value,Delta:Word'):
                with self.subTest(mode=mode,formal=formal):
                    self.assert_rejected(SOURCE.replace(formal,mode+formal))
        for kind in ('LongInt','Pointer','T','PT','^T'):
            with self.subTest(kind=kind):
                self.assert_rejected(SOURCE.replace('Value:Byte','Value:'+kind))

    def test_no_external_reference_or_alias(self):
        self.assert_rejected(SOURCE.replace('  Other(10);','  Other(Value);'))
        self.assert_rejected(SOURCE.replace('begin\n  Other(10);',
                             'procedure Tail; begin Seen:=VALUE; end;\nbegin\n  Tail; Other(10);'))
        src = SOURCE.replace('var Seen:DWord;', 'var Seen:DWord; Spare:T; Sink:PT;')
        for action in ('Mirror:=Value;', 'Value:=Orig;', 'if Value=1 then Mirror:=Orig;',
                       'Ptr:=@Spare;', 'Sink:=Ptr;', 'Ptr:=Sink;', 'Ptr:=nil;', 'Other(1);'):
            with self.subTest(action=action):
                self.assert_rejected(src.replace('Mirror:=Orig;', action))
        self.assert_rejected(src.replace('Ptr:=@Item;', 'Ptr:=@Item; Value:=0;'))

    def test_string_context_stays_guarded(self):
        src = SOURCE.replace('var Seen:',TEXT+'var Seen:')
        for bad in (src.replace('Mirror:=Orig;', 'Ptr:=nil;'), src.replace('Other(10);','Other;'),
                    src.replace('Value:Byte', 'var Value:Byte'), src.replace('Value','Mirror')):
            with self.subTest(source=bad):
                self.assert_rejected(bad,'MP016')


if __name__ == '__main__':
    unittest.main()
