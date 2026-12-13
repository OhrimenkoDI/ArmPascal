"""Only diagnostic MP047 for proven direct integer arguments."""
import unittest
from compat.frontend import translate, CompatibilityError


SOURCE="""program SimpleCall;
var Results:array[0..2] of DWord;
procedure Save(W:Word;B:Byte);
begin
  Results[0]:=W;
  Results[1]:=B;
end;
begin
  Save(ARGS);
  Results[2]:=$600D0091;
  while True do;
end.
"""


class ArgumentTests(unittest.TestCase):
    def assert_bad(self,args,value,column=8,source=SOURCE):
        with self.assertRaises(CompatibilityError) as caught:
            translate(source.replace('ARGS',args),'Range.mpas')
        d=caught.exception
        self.assertEqual((d.code,d.line,d.column),('MP047',9,column))
        self.assertIn(f'argument {value} ',d.message)

    def test_exact_bounds_and_signed_literals(self):
        for args in ('0,0','$FFFF,$FF','-0,+0','65535+1-1, 256-1','1+(-1), (255-1)+1',
                     'Word($1FFFF), Byte(257)','(Word(131071)),Byte(-1)','1,Byte(255+1)'):
            self.assertIn('Save('+args+')',translate(SOURCE.replace('ARGS',args))[0])
        for arg,n in (('$1FFFF',131071),('-1',-1),('65535+1',65536),('0-1',-1),
                      ('(65535+1)',65536),('$FFFFFFFF+2',4294967297),('32768+32768',65536)):
            self.assert_bad(arg+',257',n)
        self.assert_bad('0,256',256,10)
        self.assert_bad('0,-1',-1,10)
        self.assert_bad('0, 128+128',256,11)
        self.assert_bad('Word(65536),256',256,20)

    def test_grouped_parameters_and_later_call(self):
        src=SOURCE.replace('W:Word;B:Byte','W,B:Byte')
        self.assert_bad('256,1',256,source=src)
        self.assert_bad('1,256',256,10,src)
        self.assert_bad('0,256',256,10,SOURCE.replace('Save(ARGS);','sAVE(ARGS);'))
        for call in ('if True then Save(1,256);','repeat Save(1,256) until True;',
                     'Save(1,2); Save(1,256);'):
            with self.assertRaisesRegex(CompatibilityError,'MP047'):
                translate(SOURCE.replace('Save(ARGS);',call))
        src=SOURCE.replace('begin\n  Save(ARGS);','procedure Next; begin Save(1,256); end;\nbegin\n  Next;')
        with self.assertRaisesRegex(CompatibilityError,'MP047'):
            translate(src)

    def test_no_guessing_signatures(self):
        other='procedure Save(W,B:DWord); begin Results[0]:=W; end;\n'
        src=SOURCE.replace('ARGS','131071,257')
        for s in (src.replace('begin\n  Save(',other+'begin\n  Save('),
                  src.replace('B:Byte);','B:Byte); overload;'),
                  src.replace('W:Word;', 'var W:Word;'),
                  src.replace('W:Word;', 'W:DWord;').replace('B:Byte','B:DWord'),
                  src.replace('var Results','type Byte=DWord; var Results'),
                  src.replace('var Results','type T=record Save:Word; end; var Results'),
                  src.replace('procedure Save','procedure Save(W:Word;B:Byte); forward; procedure Save'),
                  src.replace('Save(131071','Other.Save(131071')):
            with self.subTest(src=s):
                translate(s)

    def test_expression_boundaries(self):
        for args in ('W,Byte(257)','1,256 div 2','1, 256 shl 1','1, $100 and $FF','1,256.0',
                     '1,256+Name','1,256+0.0','1,256*0','1,256+Byte(1)','1,256+','1,256,2'):
            with self.subTest(args=args):
                translate(SOURCE.replace('ARGS',args))


if __name__=='__main__':
    unittest.main()
