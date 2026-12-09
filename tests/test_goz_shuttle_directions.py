"""The Shuttle layout authorizes only the archived direction writes."""

import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject
from test_goz_shuttle_outprog import CONSUMER as PLAIN_CONSUMER, WITH


RECORD = 'tspeedRampData=record vdiv:Byte; run_state:Byte; Direction:Byte; Drive0:Byte; end;'
CONSUMER = PLAIN_CONSUMER.replace('uses uPerf;', 'uses uDriveFunMit;').replace('ClearOutProg()', 'ApplyDirections()')
DRIVE = f'''unit uDriveFunMit;
uses uTimers;
const cDirUp=0; cDirDown=1;
type {RECORD}
var DIRLeft:sbit at DIRTIM5; DIRRigth:sbit at DIRTIM2; DIRLift:sbit at DIRTIM3;
    srdL,srdR,srdLift:tspeedRampData;
implementation
end.
'''
TIMER = '''unit uTimers;
var DIRTIM2:sbit at GPIOB_ODR.9; DIRTIM3:sbit at GPIOA_ODR.15; DIRTIM5:sbit at GPIOD_ODR.15;
implementation
end.
'''
LIFT = 'DIRLift:=(srdLift.Direction=cDirUp);'
LEFT = 'DIRLeft:=(srdL.Direction=cDirUp);'
RIGHT = 'DIRRigth:=(srdR.Direction=cDirDown);'
BODY = WITH + ' ' + LIFT + ' ' + LEFT + ' ' + RIGHT


def convert(body=BODY, drive=DRIVE, timer=TIMER, consumer=CONSUMER, enabled=True, others=()):
    source = consumer.format(body=body)
    paths = ['uTranslate.mpas', 'uDriveFunMit.mpas', 'uTimers.mpas', *[path for path, _ in others]]
    project = StringProject([source, drive, timer, *[unit for _, unit in others]], paths)
    return translate(source, paths[0], target='STM32F767ZI', project_string_storage=project,
                     shuttle_fixed_sbits=enabled)


class ShuttleDirectionTests(unittest.TestCase):
    def test_exact_imported_direction_assignments(self):
        code, result = convert()
        for address, bit, source, compare in (('40020014', 15, 'srdLift', 0),
                                               ('40020C14', 15, 'srdL', 0),
                                               ('40020414', 9, 'srdR', 1)):
            self.assertIn(f'APCWriteGPIOBit(${address}, {bit}, System.Ord(uDriveFunMit.{source}.Direction = {compare}))', code)
        self.assertTrue(result['requiresGPIO'])
        self.assertFalse(result['requiresRAMBits'])

    def test_unverified_operand_chain_scope_or_extra_access(self):
        for body in (BODY.replace('srdLift.Direction', 'srdR.Direction'),
                     BODY.replace('srdLift.Direction', 'srdLift.Run_State'),
                     BODY.replace('=cDirUp', '=cDirDown'),
                     BODY.replace('=cDirUp', '=0'),
                     BODY + ' DIRLift:=1;',
                     'with ScopeProbe do begin '+ LIFT +' end; '+ LEFT +' '+ RIGHT):
            with self.subTest(body=body), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(body=body)
        for drive in (DRIVE.replace('cDirUp=0', 'cDirUp=1'),
                      DRIVE.replace('cDirUp=0', 'cDirUp:Byte=0'),
                      DRIVE.replace('Direction:Byte', 'Direction:Short'),
                      DRIVE.replace('vdiv:Byte', 'vdiv:Word'),
                      DRIVE.replace('=record', '=packed record'),
                      DRIVE.replace('srdL,srdR,srdLift:tspeedRampData;', 'srdL,srdR,srdLift:tspeedRampData; volatile;'),
                      DRIVE.replace('DIRLift:sbit at DIRTIM3', 'DIRLift:sbit at DIRTIM5')):
            with self.subTest(drive=drive), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(drive=drive)
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(timer=TIMER.replace('GPIOA_ODR.15', 'GPIOD_ODR.15'))

    def test_requires_profile_and_unambiguous_names(self):
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(enabled=False)
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(consumer=CONSUMER.replace('uTranslate;', 'WrongUnit;'))
        for declaration in ('srdLift:Byte', 'cDirUp:Byte', 'uDriveFunMit:Byte'):
            with self.subTest(declaration=declaration), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(consumer=CONSUMER.replace('var ScopeProbe', f'var {declaration}; ScopeProbe'))
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(consumer=CONSUMER.replace('uses uDriveFunMit;', 'uses uDriveFunMit, Rival;'),
                    others=(('Rival.mpas', 'unit Rival; const cDirUp=0; implementation end.'),))


if __name__ == '__main__':
    unittest.main()
