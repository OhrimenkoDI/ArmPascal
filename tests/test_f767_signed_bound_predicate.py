"""Check signed SmallInt predicates block unverified operand forms."""

import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject


TARGET = 'STM32F767ZI'
PROGRAM = 'G2TUltraPredicate'
STATE = 'unit uMainVar; var TimerUltraSlow,TimerUltraStop:Integer; implementation end.'
PERF = '''unit uPerf;
var AllBits:DWord;
  fXUZ1_UltraSlow:sbit at AllBits.15;
  sUltraSlow:sbit at AllBits.13;
implementation end.
'''
CONSTANTS = 'unit uMainConst; const cUltraSon=2; implementation end.'
BODY = '''
if (fXUZ1_UltraSlow=0)and(sUltraSlow=0)and(TimerUltraSlow>0) then dec(TimerUltraSlow);
if (fXUZ1_UltraSlow=1)and(sUltraSlow=1)and(TimerUltraSlow<cUltraSon) then inc(TimerUltraSlow);
'''


def source(statements=BODY):
    return f'''program {PROGRAM};
uses uMainVar,uPerf,uMainConst;
procedure UpdateCounter;
begin {statements} end;
begin UpdateCounter(); while true do; end.
'''


def convert(body=BODY,state=STATE,constants=CONSTANTS,scope=None):
    program = source(body)
    files = [PROGRAM+'.mpas','uMainVar.mpas','uPerf.mpas','uMainConst.mpas']
    project = StringProject([program,state,PERF,constants],files)
    return translate(program,files[0],target=TARGET,project_string_storage=project,approved_with=scope)


class F767SignedBoundPredicates(unittest.TestCase):
    def test_literal_and_direct_imported_constant(self):
        code, result = convert(scope={})
        self.assertIn('uMainVar.TimerUltraSlow > 0',code)
        self.assertIn('uMainVar.TimerUltraSlow < 2',code)
        self.assertIn('uMainVar.TimerUltraSlow < 32767',
                      convert(constants=CONSTANTS.replace('=2','=32767'),scope={})[0])
        self.assertEqual(code.count('APCReadRAMBit(System.PtrUInt(@uPerf.AllBits), 32, 15)'),2)
        self.assertEqual(code.count('APCReadRAMBit(System.PtrUInt(@uPerf.AllBits), 32, 13)'),2)
        self.assertTrue(result['requiresRAMBits'])

    def test_rejects_out_of_range_unsupported_operator_and_dynamic_operand(self):
        for comparison in ('TimerUltraSlow>32768','TimerUltraSlow<cUltraSon+1',
                           'TimerUltraSlow>=0','TimerUltraSlow>-1','TimerUltraSlow>TimerUltraStop',
                           'TimerUltraSlow>$FFFFFFFF'):
            with self.subTest(comparison=comparison), self.assertRaisesRegex(CompatibilityError,'MP022'):
                convert(body=BODY.replace('TimerUltraSlow>0',comparison),scope={})
        with self.assertRaisesRegex(CompatibilityError,'MP022'):
            convert(constants=CONSTANTS.replace('=2','=32768'),scope={})
        with self.assertRaisesRegex(CompatibilityError,'MP022'):
            convert()

    def test_requires_verified_ordinary_signed_storage(self):
        for state in (STATE.replace('Integer;', 'Integer; absolute $40000000;'),
                      STATE.replace('Integer;', 'Integer; volatile;'),
                      STATE.replace(' var ', ' implementation var ').replace('; implementation end.','; end.')):
            with self.subTest(state=state), self.assertRaisesRegex(CompatibilityError,'MP022'):
                convert(state=state,scope={})


if __name__ == '__main__':
    unittest.main()
