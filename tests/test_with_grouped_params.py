"""Grouped value parameters must not let reference or shadowed names into WITH."""
import unittest

from compat.frontend import CompatibilityError, translate


SOURCE = """program GroupedProbe;
type T=record Orig:Word;Mirror:Word;end;
     PT=^T;
procedure Store(A,B:Word);
var Item:T;
    Ptr:PT;
begin
  Item.Orig:=A;
  Ptr:=@Item;
  with Ptr^ do begin
    Mirror:=Orig;
  end;
  Item.Orig:=B;
end;
begin
  Store(1,2);
end.
"""
TEXT = 'TText=record Head:string[4];end;\n'


class GroupedWithTests(unittest.TestCase):
    def assert_rejected(self, source, code='MP021', line=10, column=11):
        with self.assertRaises(CompatibilityError) as caught:
            translate(source, 'GroupedProbe.mpas')
        diagnostic = caught.exception
        self.assertEqual((diagnostic.code, diagnostic.line, diagnostic.column), (code, line, column))

    def test_two_value_parameters(self):
        for source in (SOURCE, SOURCE.replace('PT=^T;', '').replace('Ptr:PT;', 'Ptr:^T;')):
            for text in ('', TEXT):
                with self.subTest(source=source, text=text):
                    translated, _ = translate(source.replace('procedure Store', text+'procedure Store'))
                    for phrase in ('Store(A,B:Word)', 'Item.Orig:=A;', 'Ptr:=@Item;',
                                   'with Ptr^ do begin', 'Mirror:=Orig;', 'Item.Orig:=B;'):
                        self.assertIn(phrase, translated)

    def test_several_groups_and_mixed_scalar_parameters(self):
        for header, arguments in (
            ('A:Word;B:Word', '1,2'),
            ('A,B,C:Word', '1,2,3'),
            ('A,B:Word;C,D:Byte;E,F:DWord', '1,2,3,4,5,6'),
            ('Before:Byte;A,B:Word;After:DWord', '3,1,2,4'),
            ('A {first}, b: wOrD; C,D,E:Byte', '1,2,3,4,5'),
        ):
            with self.subTest(header=header):
                src = SOURCE.replace('A,B:Word', header).replace('Store(1,2)', f'Store({arguments})')
                translated, _ = translate(src.replace('Ptr:PT;', 'Ptr:PT; LowVal,HighVal:Word;'))
                self.assertIn('with Ptr^ do begin', translated)

    def test_reject_reference_groups_at_every_position(self):
        for modifier in ('VAR', 'const', 'out', 'constref'):
            for header in (f'{modifier} A,B:Word', f'A:Word;{modifier} B,C:Word',
                           f'A,B:Word;{modifier} C,D:Byte', f'A,B:Word;{modifier} C:Byte;D,E:DWord'):
                with self.subTest(header=header):
                    self.assert_rejected(SOURCE.replace('A,B:Word', header))

    def test_actual_var_arguments_cannot_hide_behind_a_group(self):
        src = SOURCE.replace('procedure Store(A,B:Word);',
                             'var Left,Right:Word; procedure Store(var A,B:Word);')
        self.assert_rejected(src.replace('Store(1,2)', 'Store(Left,Right)'))

    def test_types_and_delimiters_must_be_proven(self):
        for header in ('A,B:PT', 'A,B:^T', 'A,B:T', 'A,B:Pointer', 'A,B:LongInt',
                       'A,B:Word=1', 'A,,B:Word', 'A,B:Word;', 'A,B, :Word', 'A,B:Word;C,D:PT'):
            with self.subTest(header=header):
                self.assert_rejected(SOURCE.replace('A,B:Word', header))
        alias = SOURCE.replace('PT=^T;', 'PT=^T; AliasWord=Word;')
        self.assert_rejected(alias.replace('A,B:Word', 'A,B:AliasWord'))

    def test_conflicting_names_and_wrong_group_arity(self):
        for name in ('oRiG', 'MIRROR', 'Item', 'ptr', 'Store', 'GroupedProbe',
                     'T', 'PT', 'System', 'Byte', 'word', 'DWord', 'a', 'B'):
            for header in (f'{name},C:Byte;A,B:Word', f'A,B:Word;C,{name},D:DWord',
                           f'A,B:Word;C,{name}:Word'):
                with self.subTest(header=header):
                    self.assert_rejected(SOURCE.replace('A,B:Word', header))
        for declaration in ('var b:Byte;', 'const a=1;', 'type TTag=(Empty,b);'):
            with self.subTest(declaration=declaration):
                self.assert_rejected(SOURCE.replace('procedure Store', declaration+' procedure Store'))

    def test_pointer_and_body_guards_survive(self):
        src = SOURCE.replace('procedure Store', 'var Other:T; Sink:PT; procedure Store')
        for action in ('Mirror:=A;', 'B:=Orig;', 'if A=1 then Mirror:=Orig;', 'Store(A,B);',
                       'Ptr:=@Other;', 'Ptr:=nil;', 'Ptr:=Sink;', 'Sink:=Ptr;'):
            with self.subTest(action=action):
                self.assert_rejected(src.replace('Mirror:=Orig;', action))
        for declaration in ('OtherPtr:PT;', 'Shadow:Word absolute Item;', 'X,Y:PT;', 'A:Word;'):
            with self.subTest(declaration=declaration):
                self.assert_rejected(src.replace('Ptr:PT;', 'Ptr:PT; '+declaration))
        self.assert_rejected(src.replace('Ptr:=@Item;', 'if A=1 then Ptr:=@Item;'))

    def test_string_context_stays_guarded(self):
        src = SOURCE.replace('procedure Store', TEXT+'procedure Store')
        good = src.replace('A,B:Word', 'A,Mirror:Word').replace('Item.Orig:=B;', 'Item.Orig:=Mirror;')
        self.assertIn('Item.Orig:=Mirror;', translate(good)[0])
        for bad in (src.replace('A,B:Word', 'var A,B:Word'), src.replace('A,B:Word', 'Mirror,MIRROR:Word'),
                    src.replace('Mirror:=Orig;', 'Ptr:=nil;'), src.replace('Mirror:=Orig;', 'Mirror:=B;')):
            with self.subTest(source=bad):
                self.assert_rejected(bad, 'MP016', 11, 3)


if __name__ == '__main__':
    unittest.main()
