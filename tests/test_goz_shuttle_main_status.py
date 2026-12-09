"""Verify the two gated GOZ-Shuttle fixed MainStatus sbit stores."""

import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject
from test_goz_shuttle_outprog import CONSUMER, WITH


OWNER = ('unit uPerf; var MainStatus:DWord; absolute 0x2000F000; '
         'msManEmerStop:sbit at MainStatus.0; implementation end.')
STORES = 'begin msManEmerStop:=1; exit; end; begin msManEmerStop:=0; end;'


def convert(*, body=STORES+' '+WITH, owner=OWNER, consumer=CONSUMER, enabled=True):
    source = consumer.format(body=body)
    path, owner_path = 'uTranslate.mpas', 'uPerf.mpas'
    project = StringProject([source, owner], [path, owner_path])
    return translate(source, path, target='STM32F767ZI', project_string_storage=project,
                     shuttle_fixed_sbits=enabled)


class ShuttleMainStatusTests(unittest.TestCase):
    def test_exact_status_stores(self):
        code, result = convert()
        self.assertIn('APCWriteRAMBit($2000F000, 32, 0, $1)', code)
        self.assertIn('APCWriteRAMBit($2000F000, 32, 0, $0)', code)
        self.assertTrue(result['requiresRAMBits'])
        self.assertFalse(result['requiresGPIO'])

    def test_requires_verified_layout_and_consumer(self):
        with self.assertRaisesRegex(CompatibilityError, 'MP022.*ordinary F767 RAM'):
            convert(enabled=False)
        with self.assertRaisesRegex(CompatibilityError, 'MP022.*ordinary F767 RAM'):
            convert(consumer=CONSUMER.replace('unit uTranslate;', 'unit uMainCycle;'))

    def test_rejects_changed_bit_owner_or_address(self):
        owners = [OWNER.replace('MainStatus.0', 'MainStatus.1'),
                  OWNER.replace('0x2000F000', '0x2000F004'),
                  OWNER.replace('MainStatus:DWord', 'MainStatus:Word'),
                  OWNER.replace('unit uPerf;', 'unit NotPerf;')]
        for owner in owners[:-1]:
            with self.subTest(owner=owner), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(owner=owner)
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(owner=owners[-1], consumer=CONSUMER.replace('uses uPerf;', 'uses NotPerf;'))

    def test_rejects_read_changed_branch_or_inside_with(self):
        bodies = [STORES.replace(':=1', ':=0'), STORES.replace(' exit;', ''),
                  STORES + ' if msManEmerStop=0 then exit;',
                  WITH + ' if msManEmerStop=0 then exit;',
                  'with ScopeProbe do begin '+STORES+' end;']
        for body in bodies:
            if not body.lower().startswith('with '):
                body += ' '+WITH
            with self.subTest(body=body), self.assertRaisesRegex(CompatibilityError, 'MP022.*WITH'):
                convert(body=body)


if __name__ == '__main__':
    unittest.main()
