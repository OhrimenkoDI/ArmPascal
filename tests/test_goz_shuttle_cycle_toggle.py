"""Verify the exact gated self-toggle of MainStatus.16 in Shuttle."""

import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject
from test_goz_shuttle_outprog import CONSUMER, WITH


OWNER = ('unit uPerf; var MainStatus:DWord; absolute 0x2000F000; '
         'sCycleRunEn:sbit at MainStatus.16; implementation end.')
STMT = 'sCycleRunEn:=not sCycleRunEn; exit;'
BODY = WITH + ' ' + STMT
CONSUMER = CONSUMER.replace('ClearOutProg()', 'ToggleCycle()')


def convert(*, body=BODY, owner=OWNER, consumer=CONSUMER, enabled=True):
    source = consumer.format(body=body)
    path, owner_path = 'uTranslate.mpas', 'uPerf.mpas'
    project = StringProject([source,owner], [path,owner_path])
    return translate(source, path, target='STM32F767ZI', project_string_storage=project,
                     shuttle_fixed_sbits=enabled)


class ShuttleCycleToggleTests(unittest.TestCase):
    def test_self_toggle_uses_numeric_not_and_generic_read_modify_write(self):
        code, result = convert()
        self.assertIn('APCWriteRAMBit($2000F000, 32, 16, (APCReadRAMBit($2000F000, 32, 16) xor 1))', code)
        self.assertTrue(result['requiresRAMBits'])
        self.assertFalse(result['requiresGPIO'])

    def test_profile_only_verified_owner_and_bit(self):
        for owner in (OWNER.replace('MainStatus.16', 'MainStatus.17'),
                      OWNER.replace('0x2000F000', '0x2000F004'),
                      OWNER.replace('MainStatus:DWord', 'MainStatus:Word')):
            with self.subTest(owner=owner), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(owner=owner)
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(enabled=False)
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(consumer=CONSUMER.replace('unit uTranslate;', 'unit uMainCycle;'))

    def test_no_other_forms_or_toggle_inside_with(self):
        forms = [BODY.replace('not sCycleRunEn', '1'), BODY.replace('not sCycleRunEn', 'not (sCycleRunEn)'),
                 BODY.replace(' exit;', ''), BODY + ' if sCycleRunEn=0 then exit;',
                 'with ScopeProbe do begin '+STMT+' end;']
        for body in forms:
            with self.subTest(body=body), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(body=body)


if __name__ == '__main__':
    unittest.main()
