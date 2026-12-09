"""Check the exact statically verified ForceLIFTBit forms and scope."""

import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject
from test_goz_shuttle_outprog import CONSUMER, WITH


OWNER = ('unit uPerf; var MainStatus:DWord; absolute 0x2000F000; '
         'ForceLIFTBit:sbit at MainStatus.23; implementation end.')
GUARD = 'if ForceLIFTBit=0 then exit;'
PAIR = 'if bval=1 then begin ForceLIFTBit:=1; end else begin ForceLIFTBit:=0; end; exit;'
BODY = ' '.join((GUARD, WITH, PAIR))
CONSUMER = CONSUMER.replace('ClearOutProg()', 'ProbeForce(bval:Byte)')


def convert(*, body=BODY, owner=OWNER, consumer=CONSUMER, enabled=True):
    source = consumer.format(body=body)
    path, owner_path = 'uTranslate.mpas', 'uPerf.mpas'
    project = StringProject([source, owner], [path, owner_path])
    return translate(source, path, target='STM32F767ZI', project_string_storage=project,
                     shuttle_fixed_sbits=enabled)


class ShuttleForceLiftTests(unittest.TestCase):
    def test_exact_guard_and_pair(self):
        code, result = convert()
        self.assertIn('if (APCReadRAMBit($2000F000, 32, 23) = $0) then exit', code)
        self.assertIn('APCWriteRAMBit($2000F000, 32, 23, $1)', code)
        self.assertIn('APCWriteRAMBit($2000F000, 32, 23, $0)', code)
        self.assertTrue(result['requiresRAMBits'])
        self.assertFalse(result['requiresGPIO'])

    def test_movement_flag_uses_the_same_forms_at_bit_22(self):
        owner = OWNER.replace('ForceLIFTBit', 'ForceMoveBit').replace('.23', '.22')
        body = BODY.replace('ForceLIFTBit', 'ForceMoveBit')
        code, result = convert(body=body, owner=owner)
        self.assertIn('if (APCReadRAMBit($2000F000, 32, 22) = $0) then exit', code)
        self.assertIn('APCWriteRAMBit($2000F000, 32, 22, $1)', code)
        self.assertIn('APCWriteRAMBit($2000F000, 32, 22, $0)', code)
        self.assertTrue(result['requiresRAMBits'])
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(body=body, owner=owner.replace('.22', '.23'))
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(body=body.replace('ForceMoveBit=0', 'ForceMoveBit=1'), owner=owner)
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(body=body, owner=owner, enabled=False)

    def test_layout_owner_and_width_required(self):
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(enabled=False)
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(consumer=CONSUMER.replace('unit uTranslate;', 'unit uMainCycle;'))
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(owner=OWNER.replace('unit uPerf;', 'unit Unrelated;'),
                    consumer=CONSUMER.replace('uses uPerf;', 'uses Unrelated;'))
        for owner in (OWNER.replace('MainStatus.23', 'MainStatus.22'),
                      OWNER.replace('0x2000F000', '0x2000F004'),
                      OWNER.replace('MainStatus:DWord', 'MainStatus:Word')):
            with self.subTest(owner=owner), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(owner=owner)

    def test_rejects_altered_forms_or_access_inside_with(self):
        bodies = [WITH+' '+PAIR, BODY.replace('if ForceLIFTBit=0', 'if ForceLIFTBit=1'),
                  BODY.replace('if ForceLIFTBit=0', 'if not ForceLIFTBit'),
                  BODY.replace('if bval=1', 'if bval=2'), BODY.replace('ForceLIFTBit:=1', 'ForceLIFTBit:=bval'),
                  BODY.replace('else begin ForceLIFTBit:=0; end;', ''),
                  GUARD+' with ScopeProbe do begin '+PAIR+' end;']
        for body in bodies:
            with self.subTest(body=body), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(body=body)


if __name__ == '__main__':
    unittest.main()
