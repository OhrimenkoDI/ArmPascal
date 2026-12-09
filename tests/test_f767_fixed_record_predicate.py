"""Reject ambiguous or unsupported types in the verified DTCM expression."""
import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject


BANK = """unit BatteryData;
interface
type
  TCell = record Energy:Word; Voltage:Real; end;
  TMain = record Cell:TCell; end;
var Battery:TMain; absolute $2000F000;
implementation end."""
BITS = "unit Flags; var FlagWord:DWord; Ready:sbit at FlagWord.0; implementation end."
SOURCE = """program Probe; uses BatteryData, Flags; begin
  if (Battery.Cell.Energy<25) and (Battery.Cell.Voltage<275) and Ready then Halt;
end."""


def convert(source=SOURCE, bank=BANK, bits=BITS, *, approved=True):
    paths = ['Probe.mpas', 'BatteryData.mpas', 'Flags.mpas']
    project = StringProject([source, bank, bits], paths)
    return translate(source, paths[0], target='STM32F767ZI', project_string_storage=project,
                     approved_with={} if approved else None)[0]


class FixedRecordPredicateTests(unittest.TestCase):
    def test_exact_width_and_single_precision(self):
        code = convert()
        self.assertIn('BatteryData.Battery.Cell.Energy < $19', code)
        self.assertIn('BatteryData.Battery.Cell.Voltage < System.Single(275)', code)
        self.assertIn('APCReadRAMBit', code)
        self.assertIn('System.LongWord', code)

    def test_reject_ordinary_or_packed_storage(self):
        for bank in (BANK.replace(' absolute $2000F000;', ''),
                     BANK.replace('TCell = record', 'TCell = packed record'),
                     BANK.replace('Voltage:Real', 'Voltage:Extended')):
            with self.subTest(bank=bank), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(bank=bank)

    def test_reject_unverified_or_shadowed_root(self):
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(approved=False)
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(SOURCE.replace('Flags; begin', 'Flags; var Battery:DWord; begin'))

    def test_named_longint_array_accepts_only_literal_in_range(self):
        bank = BANK.replace('  TCell = record Energy:Word; Voltage:Real; end;',
                            '  Values = array[0..3] of LongInt;\n  TCell = record Energy:Values; end;')
        source = SOURCE.replace('(Battery.Cell.Energy<25) and (Battery.Cell.Voltage<275)',
                                '(Battery.Cell.Energy[2]=5)')
        code = convert(source,bank)
        self.assertIn('BatteryData.Battery.Cell.Energy[2] = 5',code)
        for index in ('4','-1','Item'):
            with self.subTest(index=index), self.assertRaisesRegex(CompatibilityError,'MP022'):
                convert(source.replace('[2]',f'[{index}]'),bank)

    def test_reject_inexact_literal_and_float_bitwise_operation(self):
        for expr in (SOURCE.replace('Voltage<275', 'Voltage<16777217'),
                     SOURCE.replace('Voltage<275', 'Voltage and Ready')):
            with self.subTest(expr=expr), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(expr)


if __name__ == '__main__':
    unittest.main()
