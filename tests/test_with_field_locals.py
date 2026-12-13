"""Only a unique plain local may be hidden by a proven WITH field."""
import unittest
from compat.frontend import translate, CompatibilityError, original_location


SOURCE = """program FieldScope;
type TAlias=Word;
     T=record Orig:Byte; Mirror:Word; end;
     PT=^T;
var Results:array[0..4] of DWord;
procedure Store;
var Item:T;
    Ptr:PT;
    Orig:TAlias;
    Mirror:DWord;
begin
  Orig:=4098;
  Mirror:=$1ABCD;
  Item.Orig:=17;
  Item.Mirror:=18;
  Ptr:=@Item;
  with Ptr^ do begin
    Orig:=255;
    Mirror:=Orig;
  end;
  Results[0]:=Orig;
  Results[1]:=Mirror;
  Results[2]:=Item.Orig;
  Results[3]:=Item.Mirror;
end;
begin
  Store;
  Results[4]:=$600D0085;
  while True do;
end.
"""
TEXT = '     TText=record Head:string[4];end;\n'


class LocalFieldTests(unittest.TestCase):
    def reject(self, src):
        for text in ('',TEXT):
            candidate=src.replace('var Results:', text+'var Results:')
            with self.subTest(source=candidate):
                with self.assertRaises(CompatibilityError) as caught:
                    translate(candidate,'FieldScope.mpas')
                line=candidate.count('\n',0,candidate.index('with Ptr^'))+1
                d=caught.exception
                self.assertEqual((d.code,d.line,d.column),
                                 ('MP016',line,3) if text else ('MP021',line,11))

    def test_scopes_and_mapping(self):
        for text in ('',TEXT):
            for pointer in (SOURCE,SOURCE.replace('PT=^T;', '').replace('Ptr:PT;', 'Ptr:^T;')):
                src=pointer.replace('var Results:',text+'var Results:')
                src=src.replace('Orig:TAlias;', 'oRIG:tAliAs;').replace('Mirror:=Orig;', 'mIRror:=OrIG;')
                generated,mapping=translate(src,'FieldScope.mpas')
                for fragment in ('oRIG:tAliAs;', 'Orig:=4098;', 'with Ptr^', 'mIRror:=OrIG;', 'Results[0]:=Orig;'):
                    self.assertIn(fragment,generated)
                    offset=src.index(fragment)
                    row=src.count('\n',0,offset)+1
                    column=generated.splitlines()[row-1].index(fragment)+1
                    self.assertEqual(original_location(mapping,row,column),(row,offset-src.rfind('\n',0,offset)))

    def test_field_range_not_local_range(self):
        for kind in ('Byte','Word','DWord'):
            src=SOURCE.replace('TAlias=Word;',f'TAlias={kind};').replace('Orig:=4098;', 'Orig:=7;')
            self.assertIn('Mirror:=Orig;',translate(src)[0])
            self.reject(src.replace('Orig:=255;', 'Orig:=256;'))
            self.reject(src.replace('Mirror:=Orig;', 'Orig:=Mirror;'))
            self.reject(src.replace('Mirror:=Orig;', 'if Orig=256 then Mirror:=Orig;'))
            self.reject(src.replace('Mirror:=Orig;', 'Mirror:=65536;'))
        src=SOURCE.replace('Mirror:DWord;', 'Mirror:Byte;').replace('Mirror:=$1ABCD;', 'Mirror:=1;')
        self.assertIn('Mirror:=65535;',translate(src.replace('Mirror:=Orig;', 'Mirror:=65535;'))[0])

    def test_alias_proof(self):
        for declaration in ('TAlias=LongInt;', 'TAlias=T;', 'TAlias=Unknown;', 'TAlias=^T;',
                            'TAlias=PT;', 'TAlias=Word; tAlias=DWord;', 'TS=Word; TAlias=TS;',
                            'TAlias=array[0..1] of Byte;', 'TAlias=record X:Byte; end;'):
            self.reject(SOURCE.replace('TAlias=Word;',declaration))
        self.reject(SOURCE.replace('type TAlias=Word;', 'const TAlias=Word; type'))
        self.reject(SOURCE.replace('Orig:TAlias;', 'Orig:TAlias absolute Ptr;'))

    def test_ambiguity(self):
        for local in ('A,Orig:Word;', 'Orig,A:Word;', 'Orig:Word; ORIG:Byte;',
                      'Orig:LongInt;', 'Orig:PT;', 'Orig:Word=1;'):
            self.reject(SOURCE.replace('Orig:TAlias;', local))
        for declaration in ('var Orig:Byte;', 'const Orig=1;', 'type T2=record Orig:Word; end;',
                            'type E=(None,Orig);'):
            self.reject(SOURCE.replace('var Results:',declaration+' var Results:'))
        self.reject(SOURCE.replace('procedure Store;', 'procedure Store(Orig:Word);'))
        self.reject(SOURCE.replace('procedure Store;', 'procedure Peer; var Orig:Word; begin end; procedure Store;'))

    def test_local_is_not_exported(self):
        self.reject(SOURCE.replace('Results[4]:=', 'Results[0]:=Orig; Results[4]:='))
        peer='procedure Peek; begin Results[0]:=Mirror; end; '
        self.reject(SOURCE.replace('procedure Store;',peer+'procedure Store;'))
        qualified=SOURCE.replace('var Results:', 'var Extra:T; Results:')
        self.assertIn('Extra.Mirror:=1;', translate(qualified.replace('Results[4]:=', 'Extra.Mirror:=1; Results[4]:='))[0])

    def test_pointer_and_called_names_remain_guarded(self):
        for new in ('Ptr:=nil;', 'Ptr:=@Item;', 'Store;', 'Orig:=Ptr;', 'Mirror:=Item.Orig;',
                    'Store(Orig);', 'Mirror:=Missing;'):
            self.reject(SOURCE.replace('Mirror:=Orig;',new))
        for binding in ('Ptr:=@Item; Store;', 'if True then Ptr:=@Item;', 'Ptr:=@Item; Ptr:=nil;'):
            self.reject(SOURCE.replace('Ptr:=@Item;',binding))


if __name__=='__main__':
    unittest.main()
