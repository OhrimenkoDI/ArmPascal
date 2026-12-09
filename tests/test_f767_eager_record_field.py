import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject


BANK = 'unit GateData; type TGate = record Padding:Word; Available:DWord; end; var Gate:TGate; implementation end.'
BITS = 'unit GateBits; var InputWord:DWord; Ready:sbit at InputWord.B2; implementation end.'
EXPRESSION = '(Gate.Available>0) and (Ready=1)'
SOURCE = f'program Probe; uses GateData, GateBits; begin if {EXPRESSION} then Halt; end.'


def convert(source, *units, target='STM32F767ZI'):
    paths = ['Probe.mpas', *(f'Unit{index}.mpas' for index in range(len(units)))]
    storage = StringProject([source, *units], paths)
    return translate(source, paths[0], target=target, project_string_storage=storage)[0]


class EagerRecordFieldTests(unittest.TestCase):
    def test_public_dword_and_ram_bit_use_eager_integer_and(self):
        code = convert(SOURCE, BANK, BITS)
        self.assertIn('System.LongWord(((GateData.Gate.available > $0))) and '
                      'System.LongWord(((APCReadRAMBit(System.PtrUInt(@GateBits.InputWord), 32, 2) = $1)))', code)

    def test_only_ordinary_public_dword_field(self):
        for bank in (BANK.replace('Available:DWord', 'Available:LongInt'),
                     BANK.replace('Available:DWord', 'Available:Word'),
                     BANK.replace('= record', '= packed record'),
                     BANK.replace('Gate:TGate;', 'Gate:TGate; absolute $2000F000;'),
                     BANK.replace('var Gate:TGate; implementation', 'implementation var Gate:TGate;')):
            with self.subTest(bank=bank), self.assertRaisesRegex(CompatibilityError,'MP022.*(record owner|DWord record field)'):
                convert(SOURCE, bank, BITS)

    def test_reject_ambiguous_and_shadowed_storage(self):
        for source, units, message in (
            (SOURCE.replace('GateBits;', 'GateBits, Other;'),
             (BANK, BITS, 'unit Other; var Gate:DWord; implementation end.'), 'one visible record owner'),
            (SOURCE.replace('GateBits;', 'GateBits; var Gate:DWord;'), (BANK, BITS), 'visible declaration'),
            (SOURCE.replace('GateBits;', 'GateBits; var GateData:DWord;'), (BANK, BITS), 'visible declaration'),
            (SOURCE.replace('GateData, ', 'Other, '),
             (BANK, BITS, 'unit Other; uses GateData; implementation end.'), 'one visible record owner'),
        ):
            with self.subTest(source=source), self.assertRaisesRegex(CompatibilityError,'MP022.*'+message):
                convert(source, *units)

    def test_other_operators_contexts_and_sources_stay_guarded(self):
        for old,new in (('>0', '=0'), ('>0', '>1'), ('Ready=1', 'Ready=0'),
                        (' and ', ' or '), ('if ', 'while '), (' then ', ' do '),
                        ('Gate.Available', 'GateData.Gate.Available')):
            with self.subTest(old=old,new=new), self.assertRaisesRegex(CompatibilityError,'MP022'):
                convert(SOURCE.replace(old,new),BANK,BITS)
        with self.assertRaisesRegex(CompatibilityError,'MP022'):
            convert(SOURCE, BANK, BITS.replace('InputWord.B2','GPIOA_IDR.B2'))


if __name__ == '__main__':
    unittest.main()
