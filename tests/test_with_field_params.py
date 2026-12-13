"""Only closed calls to the owner can hide a by-value parameter in pointer WITH."""
import unittest
from compat.frontend import translate, CompatibilityError
from test_with_grouped_params import SOURCE as GROUPED, TEXT


SOURCE=GROUPED.replace('A,B:Word','Orig,Mirror:Word').replace(':=A;',':=Orig;').replace(':=B;',':=Mirror;')
LIMIT="""program LimitScope;
type T=record Orig:Byte; Mirror:Word; end;
     PT=^T;
var Results:array[0..4] of DWord;
procedure Store(Orig:Word; Mirror:Byte);
var Item:T;
    Ptr:PT;
begin
  Ptr:=@Item;
  with Ptr^ do begin
    Orig:=17;
    Mirror:=Orig;
  end;
  Results[0]:=Orig;
  Results[1]:=Mirror;
  Results[2]:=Item.Orig;
  Results[3]:=Item.Mirror;
end;
begin
  Store(ARGS);
  Results[4]:=$600D0085;
  while True do;
end.
"""
BAD={'overflow':'$1FFFF,257','negative':'-1,-1','expression':'65535+1, 255+1'}


class FieldParameterTests(unittest.TestCase):
    def reject(self,src):
        for text in ('',TEXT):
            candidate=src.replace('procedure Store',text+'procedure Store')
            with self.subTest(candidate=candidate):
                with self.assertRaises(CompatibilityError) as caught:
                    translate(candidate,'FieldParam.mpas')
                d=caught.exception
                line=candidate.count('\n',0,candidate.index('with Ptr^'))+1
                self.assertEqual((d.code,d.line,d.column),
                                 ('MP016',line,3) if text else ('MP021',line,11))

    def test_grouped_and_separate(self):
        for header in ('Orig,Mirror:Word','mIrrOR:Byte;oRIG:DWord','Orig:Byte;Mirror:Word'):
            for pointer in (SOURCE,SOURCE.replace('PT=^T;', '').replace('Ptr:PT;', 'Ptr:^T;')):
                src=pointer.replace('Orig,Mirror:Word',header)
                for text in ('',TEXT):
                    candidate=src.replace('procedure Store',text+'procedure Store')
                    generated,_=translate(candidate)
                    for value in (header,'Item.Orig:=Orig;','Mirror:=Orig;','Item.Orig:=Mirror;'):
                        self.assertIn(value,generated)

    def test_in_range_parameters_outside_and_fields_inside(self):
        src=LIMIT.replace('ARGS','$FFFF,$FF')
        self.assertIn('Mirror:=65535;',translate(src.replace('Mirror:=Orig;', 'Mirror:=65535;'))[0])
        self.reject(src.replace('Orig:=17;', 'Orig:=256;'))
        self.reject(src.replace('Mirror:=Orig;', 'Orig:=Mirror;'))
        self.reject(src.replace('Mirror:=Orig;', 'if Orig=256 then Mirror:=Orig;'))
        self.assertIn('Store($FFFFFFFF,0);',translate(
            src.replace('Store(Orig:Word','Store(Orig:DWord').replace('$FFFF,$FF','$FFFFFFFF,0'))[0])

    def test_argument_ranges_and_locations(self):
        for arguments in (*BAD.values(),'1,256','0,$100','65536,1','1,1.0','1,$100000000',
                          '1,(0)','1,unknown','1,'+'9'*1000):
            src=LIMIT.replace('ARGS',arguments)
            with self.assertRaises(CompatibilityError) as caught:
                translate(src,'LimitScope.mpas')
            d=caught.exception
            column=src.splitlines()[19].index('(')+2
            if arguments.startswith(('1,','0,')):
                column+=2
            self.assertEqual((d.code,d.line,d.column),('MP021',20,column))
            self.assertIn('in-range',d.message)

    def test_typed_module_arguments(self):
        src=LIMIT.replace('var Results:', 'var X:Word; Y:Byte; Results:').replace('ARGS','x,Y')
        self.assertIn('Store(x,Y);',translate(src)[0])
        for bad in ('Y,x','x,X','Missing,Y','@X,Y','x,Y+1'):
            with self.assertRaisesRegex(CompatibilityError,'MP021'):
                translate(src.replace('x,Y',bad))

    def test_caller_arity_and_borrowing(self):
        for call in ('Store;', 'Store();', 'Store(1);', 'Store(1,,2);','Store(1,2,3);',
                     'Store(1,2); Store(1);', 'Store(1,2)(3);','Store(Orig,2);','X:=Store(1,2);'):
            self.reject(SOURCE.replace('Store(1,2);',call))
        self.reject(SOURCE.replace('procedure Store','procedure Peer; begin Orig:=7; end; procedure Store'))
        self.reject(SOURCE.replace('procedure Store','procedure Peer(Orig:Word); begin end; procedure Store'))

    def test_no_aliasing_or_loss_of_owner(self):
        for mode in ('var ', 'out ', 'const ', 'constref '):
            self.reject(SOURCE.replace('Orig,Mirror:Word',mode+'Orig,Mirror:Word'))
            self.reject(SOURCE.replace('Orig,Mirror:Word','Orig:Word;'+mode+'Mirror:Word'))
        for typ in ('PT','Pointer','T','LongInt','^T'):
            self.reject(SOURCE.replace('Orig,Mirror:Word','Orig,Mirror:'+typ))
        self.reject(SOURCE.replace('var Item:T;', 'var Mirror:Word; Item:T;'))
        self.reject(SOURCE.replace('Orig,Mirror:Word','Orig,ORIG:Word'))
        for action in ('Mirror:=Ptr;', 'Ptr:=nil;', 'Ptr:=@Item;', 'Store(1,2);'):
            self.reject(SOURCE.replace('Mirror:=Orig;',action))
        self.reject(SOURCE.replace('Ptr:=@Item;', 'Ptr:=@Item; Store(1,2);'))


if __name__=='__main__':
    unittest.main()
