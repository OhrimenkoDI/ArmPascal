"""Verify unsigned Byte fields in fixed records when lowering an eager RAM predicate."""

import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject


TARGET = 'STM32F767ZI'
PROGRAM = 'G2TBytePredicate'
OWNER = '''unit uMainVar;
type TMainVar=record
  Prefix:array[0..155] of Byte;
  uFront1,uFront2,uFront3,uFront4:Byte;
  Tail:array[0..79] of Byte;
end;
var MainVar:TMainVar; absolute 0x2000F000;
implementation end.
'''
PERF = '''unit uPerf;
var OutProg:DWord; absolute 0x2000F018;
  ocUZ1_UltraSlow:sbit at OutProg.26;
  ocUZ1_UltraStop:sbit at OutProg.27;
implementation end.
'''


def source(statements):
    return f'''program {PROGRAM};
uses uMainVar,uPerf;
procedure UpdateFlags;
begin {statements} end;
begin UpdateFlags(); while true do; end.
'''


def compare(alias, threshold):
    conditions = ' or '.join(f'(MainVar.uFront{i}<{threshold})' for i in range(1,5))
    return f'{alias}:={conditions};'


BODY = compare('ocUZ1_UltraSlow',200)+compare('ocUZ1_UltraStop',100)


def convert(body=BODY,owner=OWNER,program=None,scope=None):
    program = source(body) if program is None else program
    files = [PROGRAM+'.mpas','uMainVar.mpas','uPerf.mpas']
    project = StringProject([program,owner,PERF],files)
    return translate(program,files[0],target=TARGET,project_string_storage=project,approved_with=scope)


class FixedBytePredicateTests(unittest.TestCase):
    def test_exact_unsigned_fields(self):
        code, result = convert(scope={})
        self.assertIn('APCWriteRAMBit($2000F018, 32, 26,',code)
        self.assertIn('APCWriteRAMBit($2000F018, 32, 27,',code)
        for index in range(1,5):
            self.assertEqual(code.count(f'uMainVar.MainVar.uFront{index}'),2)
        self.assertTrue(result['requiresRAMBits'])

    def test_rejects_wrong_width_unverified_memory_and_shadow(self):
        for owner in (OWNER.replace('uFront4:Byte','uFront4:Short'),
                      OWNER.replace('uFront1,uFront2,uFront3,uFront4:Byte;',
                                    'uFront1,uFront2,uFront3:Byte; uFront4:array[0..0] of Byte;'),
                      OWNER.replace('0x2000F000','0x40000000'),
                      OWNER.replace('0x2000F000;','0x2000F000; volatile;')):
            with self.subTest(owner=owner), self.assertRaisesRegex(CompatibilityError,'MP022'):
                convert(owner=owner,scope={})
        with self.assertRaisesRegex(CompatibilityError,'MP006'):
            convert(owner=OWNER.replace('TMainVar=record','TMainVar=packed record'),scope={})
        with self.assertRaisesRegex(CompatibilityError,'MP022'):
            convert(program=source(BODY).replace('procedure UpdateFlags;', 'var MainVar:Byte; procedure UpdateFlags;'),scope={})
        with self.assertRaisesRegex(CompatibilityError,'MP022'):
            convert()


if __name__ == '__main__':
    unittest.main()
