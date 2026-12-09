"""Check the exact typed Step6Hidro call family and its rejection boundary."""

import unittest

from compat.frontend import CompatibilityError, translate
from compat.goz_g2t_step6_arguments import CALLS
from compat.string_project import StringProject


TARGET = 'STM32F767ZI'
SIGNATURE = '(Step:DWord; vLevel,vSpeed:Word; Fr,Bk,Db:Boolean);'
MODULE = '''unit uMainCycle;
uses uMainVar,uLighthouse;
var Selector:Byte; ResultWord:DWord;
procedure MainCycle();
procedure Step6Hidro{signature}
implementation
var vLevel,vSpeed:Word; AllFlags:DWord;
boFront:sbit at AllFlags.2;
boBack:sbit at AllFlags.3;
boDub:sbit at AllFlags.4;
procedure Step6Hidro{signature}
begin ResultWord:=Step+vLevel+vSpeed+Ord(Fr)+Ord(Bk)+Ord(Db); end;
procedure MainCycle();
var Scratch:Word;
begin
  Scratch:=Selector;
  case Scratch of
  {calls}
  end;
end;
end.
'''
STATE = '''unit uMainVar;
type TMainVar=record StateLo:DWord; Reserved:array[4..239] of Byte; end;
var MainVar:TMainVar; absolute 0x2000F000;
implementation end.
'''
LIGHT = '''unit uLighthouse;
const tpWinG2Tpos=9;
type TFieldWindow=record FieldWinType:Byte; end;
var FieldWindow:TFieldWindow;
implementation end.
'''
FILES = ['uMainCycle.mpas','uMainVar.mpas','uLighthouse.mpas']


def make_source(module=MODULE,signature=SIGNATURE):
    calls = '\n  '.join(f'{index}: begin Step6Hidro(MainVar.StateLo-{offset},vLevel,vSpeed,boFront,boBack,'
                        f'{" ".join(dub)}); end;' for index,(offset,dub) in enumerate(CALLS))
    return module.format(calls=calls,signature=signature)


def convert(source=None,state=STATE,light=LIGHT,*,approved=True):
    source = make_source() if source is None else source
    project = StringProject([source,state,light],FILES)
    return translate(source,FILES[0],target=TARGET,project_string_storage=project,
                     approved_with={} if approved else None)


class Step6CallTests(unittest.TestCase):
    def test_explicit_evaluation_and_raw_longbool_arguments(self):
        code,result = convert()
        self.assertIn('APCStep6Step,APCStep6Window:System.LongWord;',code)
        self.assertEqual(code.count('Step6Hidro(APCStep6Step,APCStep6Level,APCStep6Speed,'
                                    'APCStep6Front,APCStep6Back,APCStep6Dub)'),5)
        front, back, window, dub = ('APCStep6'+name+':=' for name in ('Front','Back','Window','Dub'))
        self.assertLess(code.index(front),code.index(back))
        self.assertLess(code.index(back),code.index(window))
        self.assertLess(code.index(window),code.index(dub))
        self.assertTrue(result['requiresRAMBits'])

    def test_rejects_changes_to_storage_scope_signature_or_call_shape(self):
        source = make_source()
        for changed in (
            source.replace('boBack:sbit at AllFlags.3','boBack:sbit at AllFlags.1'),
            source.replace('StateLo-329','StateLo-330'),
            source.replace('Scratch:Word;','Scratch,vLevel:Word;'),
            source.replace('Scratch:Word;','Scratch,APCStep6Back:Word;'),
            source.replace('Fr,Bk,Db:Boolean','var Fr,Bk,Db:Boolean'),
            source.replace('vLevel,vSpeed:Word; AllFlags','vLevel,vSpeed:Integer; AllFlags'),
        ):
            with self.subTest(changed=changed), self.assertRaisesRegex(CompatibilityError,'MP022'):
                convert(changed)
        for state,light in ((STATE.replace('StateLo:DWord','StateLo:LongInt'),LIGHT),
                            (STATE,LIGHT.replace('FieldWinType:Byte','FieldWinType:Word')),
                            (STATE,LIGHT.replace('tpWinG2Tpos=9','tpWinG2Tpos=10'))):
            with self.subTest(state=state,light=light), self.assertRaisesRegex(CompatibilityError,'MP022'):
                convert(state=state,light=light)
        with self.assertRaisesRegex(CompatibilityError,'MP022'):
            convert(approved=False)


if __name__ == '__main__':
    unittest.main()
