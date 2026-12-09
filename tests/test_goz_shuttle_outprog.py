"""Verify the two gated GOZ-Shuttle fixed OutProg sbit clears."""

import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject


ALIASES = '''    XP15_O1:sbit at OutProg.24;
    XP15_O2:sbit at OutProg.25;
    DCDriveRight:sbit at XP15_O1;
    DCDriveLeft:sbit at XP15_O2;
'''
OWNER = 'unit uPerf; var OutProg:DWord; absolute 0x2000F018;\n' + ALIASES + 'implementation end.'
PAIR = 'DCDriveRight:=0; DCDriveLeft:=0;'
TRIPLE = 'oxK1_Start:=0; oxK2_Stop:=1; oxK1_AKB:=0;'
TRIPLE_ALIASES = '''    XP21_O1:sbit at OutProg.16;
    XP21_O2:sbit at OutProg.17;
    XP21_O3:sbit at OutProg.18;
    oxK1_Start:sbit at XP21_O2;
    oxK2_Stop:sbit at XP21_O1;
    oxK1_AKB:sbit at XP21_O3;
'''
WITH = 'with ScopeProbe do begin Count:=73; end;'
CONSUMER = '''unit uTranslate;
uses uPerf;
type TScopeProbe=record Count:Word; end;
var ScopeProbe:TScopeProbe;
procedure ClearOutProg();
implementation
procedure ClearOutProg();
begin
  {body}
end;
end.
'''


def convert(*, body=PAIR+' '+WITH, owner=OWNER, consumer=CONSUMER, enabled=True):
    source = consumer.format(body=body)
    path, owner_path = 'uTranslate.mpas', 'uPerf.mpas'
    project = StringProject([source,owner], [path,owner_path])
    return translate(source, path, target='STM32F767ZI', project_string_storage=project,
                     shuttle_fixed_sbits=enabled)


class ShuttleOutProgTests(unittest.TestCase):
    def test_exact_pair_lowered_in_order(self):
        code, result = convert()
        first = 'APCWriteRAMBit($2000F018, 32, 24, $0)'
        second = 'APCWriteRAMBit($2000F018, 32, 25, $0)'
        self.assertIn(first, code)
        self.assertIn(second, code)
        self.assertLess(code.index(first), code.index(second))
        self.assertTrue(result['requiresRAMBits'])
        self.assertFalse(result['requiresGPIO'])

    def test_triple_and_pair_lower_as_independent_ordered_sequences(self):
        owner = OWNER.replace('implementation', TRIPLE_ALIASES + 'implementation')
        code, result = convert(body=TRIPLE + ' ' + WITH + ' ' + PAIR, owner=owner)
        operations = [f'APCWriteRAMBit($2000F018, 32, {bit}, ${value})'
                      for bit, value in ((17, 0), (16, 1), (18, 0), (24, 0), (25, 0))]
        offsets = [code.index(operation) for operation in operations]
        self.assertEqual(offsets, sorted(offsets))
        self.assertTrue(result['requiresRAMBits'])
        self.assertFalse(result['requiresGPIO'])

    def test_triple_rejects_bad_order_values_binding_and_scope(self):
        owner = OWNER.replace('implementation', TRIPLE_ALIASES + 'implementation')
        bodies = [TRIPLE.replace('oxK2_Stop:=1', 'oxK2_Stop:=0') + ' ' + WITH,
                  'oxK1_AKB:=0; oxK2_Stop:=1; oxK1_Start:=0; ' + WITH,
                  'with ScopeProbe do begin ' + TRIPLE + ' end;']
        for body in bodies:
            with self.subTest(body=body), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(body=body, owner=owner)
        for changed in (owner.replace('XP21_O2:sbit at OutProg.17', 'XP21_O2:sbit at OutProg.19'),
                        owner.replace('oxK1_Start:sbit at XP21_O2', 'oxK1_Start:sbit at OutProg.17')):
            with self.subTest(owner=changed), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(body=TRIPLE + ' ' + WITH, owner=changed)
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(body=TRIPLE + ' ' + WITH, owner=owner, enabled=False)
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(body=TRIPLE + ' ' + WITH, owner=owner,
                    consumer=CONSUMER.replace('unit uTranslate;', 'unit uMainCycle;'))

    def test_option_and_original_consumer_are_required(self):
        with self.assertRaisesRegex(CompatibilityError, 'MP022.*ordinary F767 RAM'):
            convert(enabled=False)
        with self.assertRaisesRegex(CompatibilityError, 'MP022.*ordinary F767 RAM'):
            convert(consumer=CONSUMER.replace('unit uTranslate;', 'unit Other;'))

    def test_inside_with_and_changed_pair_rejected(self):
        bodies = [f'with ScopeProbe do begin {PAIR} end;',
                  WITH + ' DCDriveRight:=1; DCDriveLeft:=0;',
                  WITH + ' DCDriveLeft:=0; DCDriveRight:=0;',
                  WITH + ' DCDriveRight:=0; ScopeProbe.Count:=1; DCDriveLeft:=0;',
                  WITH + ' DCDriveRight:=0; DCDriveLeft:=0; DCDriveRight:=0;',
                  WITH + ' DCDriveRight:=0; DCDriveLeft:=(0);',
                  WITH + ' DCDriveRight:=0;',
                  WITH + ' if DCDriveRight=0 then begin end; ' + PAIR]
        for body in bodies:
            with self.subTest(body=body), self.assertRaisesRegex(CompatibilityError, 'MP022.*WITH'):
                convert(body=body)

    def test_wrong_address_width_bit_or_chain_rejected(self):
        owners = [OWNER.replace('0x2000F018', '0x2000F01C'),
                  OWNER.replace('OutProg:DWord','OutProg:Word'),
                  OWNER.replace('OutProg.24', 'OutProg.23'),
                  OWNER.replace('DCDriveRight:sbit at XP15_O1', 'DCDriveRight:sbit at OutProg.24'),
                  OWNER.replace('DCDriveRight:sbit at XP15_O1', 'DCDriveRight:sbit at XP15_O2')]
        for owner in owners:
            with self.subTest(owner=owner), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(owner=owner)

    def test_unrelated_fixed_bit_remains_blocked(self):
        owner = OWNER.replace('implementation', 'OtherBit:sbit at OutProg.26; implementation')
        with self.assertRaisesRegex(CompatibilityError, 'MP022.*ordinary F767 RAM') as context:
            convert(owner=owner, body=PAIR+' '+WITH+'\nOtherBit:=0;')
        self.assertEqual((context.exception.line, context.exception.column), (10, 1))


if __name__ == '__main__':
    unittest.main()
