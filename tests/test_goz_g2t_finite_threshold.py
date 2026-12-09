"""Check that GOZ-G2T's direction comparisons require finite typed inputs."""

import unittest

from compat.frontend import CompatibilityError, translate
from compat.goz_g2t_finite_threshold import ABS_BODY, FORM
from compat.string_project import StringProject


TARGET = 'STM32F767ZI'
MODULE = '''unit uMainCycle;
uses uMainVar,uCANDrive,uPerf,uLibProc;
procedure Step6Hidro(Step:DWord; vLevel,vSpeed:Word; Fr,Bk,Db:Boolean);
implementation
var dFront,dBack:Integer; dDun6t:Real;
procedure Step6Hidro(Step:DWord; vLevel,vSpeed:Word; Fr,Bk,Db:Boolean);
begin
  case Step of
    {body}
    ox2BackUp:=ox1FrontUp; ox2BackDn:=ox1FrontDn;
    end;
  end;
end;
end.
'''
STATE = '''unit uMainVar;
type TMainVar=record
  Prefix:array[0..211] of Byte;
  AI1UZ1,AI1UZ2:Integer;
  Tail:array[0..23] of Byte;
end;
var MainVar:TMainVar; absolute 0x2000F000;
implementation end.
'''
DRIVE = '''unit uCANDrive;
type TAllWord=record SetPointSpeed:Integer; end;
var arUZparam:array[1..4] of TAllWord;
implementation end.
'''
PERF = '''unit uPerf;
var OutProg:DWord; absolute 0x2000F018;
  ox1FrontUp:sbit at OutProg.8; ox1FrontDn:sbit at OutProg.9;
  ox2BackUp:sbit at OutProg.10; ox2BackDn:sbit at OutProg.11;
implementation end.
'''
MATH = 'unit uLibProc; function AbsR(vin:Real):Real; implementation '+' '.join(ABS_BODY)+' end.'


def convert(body=None,module=MODULE,state=STATE,math=MATH):
    body = ' '.join(FORM) if body is None else body
    source = module.format(body=body)
    files = ['uMainCycle.mpas','uMainVar.mpas','uCANDrive.mpas','uPerf.mpas','uLibProc.mpas']
    project = StringProject([source,state,DRIVE,PERF,math],files)
    return translate(source,files[0],target=TARGET,project_string_storage=project,approved_with={})


class FiniteDirectionTests(unittest.TestCase):
    def test_exact_finite_source_and_ordered_comparisons(self):
        code,result = convert()
        self.assertIn('APCWriteRAMBit($2000F018, 32, 8, System.Ord(ddun6t > System.Single(10.0)))',code)
        self.assertIn('APCWriteRAMBit($2000F018, 32, 9, System.Ord(ddun6t < System.Single(-10.0)))',code)
        self.assertIn('System.SmallInt(MikroCompat.MikroTruncPositiveSingleToWord(System.Single(vSpeed)*System.Single(0.1)',code)
        self.assertTrue(result['requiresRAMBits'])

    def test_rejects_modified_arithmetic_unproven_type_and_observable_alias(self):
        body = ' '.join(FORM)
        for variant in (body.replace(') / 2.0',') / 0.0'),
                        body.replace('ox1frontdn := ddun6t < - 10.0','ddun6t := sqrt(-1.0); ox1frontdn := ddun6t < - 10.0'),
                        body.replace('ddun6t > 10.0','ddun6t > 12.0')):
            with self.subTest(variant=variant), self.assertRaisesRegex(CompatibilityError,'MP022'):
                convert(body=variant)
        with self.assertRaisesRegex(CompatibilityError,'MP022'):
            convert(state=STATE.replace('AI1UZ1,AI1UZ2:Integer','AI1UZ1,AI1UZ2:Word'))
        with self.assertRaisesRegex(CompatibilityError,'MP022'):
            convert(math=MATH.replace('result := - vin','result := sqrt ( vin )'))
        with self.assertRaisesRegex(CompatibilityError,'MP022'):
            convert(module=MODULE.replace('dDun6t:Real;', 'dDun6t:Real; absolute $40000000;'))


if __name__ == '__main__':
    unittest.main()
