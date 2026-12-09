import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject


BANK = 'unit ByteBank; var Cell:byte; implementation end.'


def convert(source, *units, target='STM32F767ZI'):
    paths = ['Client.mpas', *(f'Unit{index}.mpas' for index in range(len(units)))]
    storage = StringProject([source, *units], paths)
    return translate(source, paths[0], target=target, project_string_storage=storage)[0]


class ImportedByteBitTests(unittest.TestCase):
    def test_numeric_assignment_qualifies_the_owner_and_keeps_source_order(self):
        bank = BANK.replace('var Cell:byte;', 'var Cell:byte; Flags:DWord; BitIn:sbit at Flags.B31;')
        result = convert('program P; uses ByteBank; begin Cell.0:=BitIn; Cell.7:=1; end.', bank)
        self.assertIn('APCWriteRAMBit(System.LongWord(@ByteBank.Cell), 8, 0, '
                      'APCReadRAMBit(System.PtrUInt(@ByteBank.Flags), 32, 31))', result)
        self.assertIn('APCWriteRAMBit(System.LongWord(@ByteBank.Cell), 8, 7, $1)', result)

    def test_implementation_uses_is_visible_inside_the_caller_body(self):
        result = convert('unit Client; procedure Run; implementation uses ByteBank; '
                         'procedure Run; begin Cell.0:=1; end; end.', BANK)
        self.assertIn('@ByteBank.Cell), 8, 0, $1)', result)

    def test_requires_one_visible_export(self):
        for source, units, diagnostic in (
            ('program P; uses ByteBank, Other; begin Cell.0:=1; end.',
             (BANK, BANK.replace('ByteBank', 'Other')), 'exactly one visible owner'),
            ('program P; uses ByteBank; var Cell:byte; begin Cell.0:=1; end.',
             (BANK,), 'may shadow RAM bit storage'),
            ('program P; uses ByteBank; procedure Task(Cell:byte); begin Cell.0:=1; end; begin end.',
             (BANK,), 'may shadow RAM bit storage'),
            ('program P; uses ByteBank; begin Cell.0:=1; end.',
             ('unit ByteBank; implementation var Cell:byte; end.',), 'directly declared scalar'),
            ('program P; uses Other; begin Cell.0:=1; end.',
             (BANK, 'unit Other; uses ByteBank; implementation end.'), 'directly declared scalar'),
            ('program P; uses ByteBank; var ByteBank:byte; begin Cell.0:=1; end.',
             (BANK,), 'owner or generated support name is shadowed'),
            ('program P; uses ByteBank, Other; begin Cell.0:=1; end.',
             (BANK, 'unit Other; var APCReadRAMBit:byte; implementation end.'), 'generated support name is shadowed'),
        ):
            with self.subTest(source=source, units=units), self.assertRaisesRegex(CompatibilityError,'MP022.*'+diagnostic):
                convert(source, *units)

    def test_reserved_helper_name_cannot_be_shadowed(self):
        with self.assertRaisesRegex(CompatibilityError,'MP013.*reserved'):
            convert('program P; uses ByteBank; var APCWriteRAMBit:byte; begin Cell.0:=1; end.', BANK)

    def test_requires_plain_byte_and_a_numeric_bit_assignment(self):
        source = 'program P; uses ByteBank; begin Cell.0:=1; end.'
        for storage in ('Cell:word;', 'Cell:byte; absolute $2000F000;',
                        'Cell:byte; volatile;', 'Cell:byte; sfr;'):
            with self.subTest(storage=storage), self.assertRaisesRegex(CompatibilityError,'MP022.*ordinary Byte'):
                convert(source, BANK.replace('Cell:byte;', storage))
        for invalid, diagnostic in (
            ('Cell.8:=1;', 'exceeds the declared storage width'),
            ('Cell.B0:=1;', 'numeric bit assignment'),
            ('ByteBank.Cell.0:=1;', 'Qualified/addressed'),
            ('if Cell.0=1 then Halt;', 'numeric bit assignment'),
        ):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(CompatibilityError,'MP022.*'+diagnostic):
                convert(source.replace('Cell.0:=1;', invalid), BANK)
        with self.assertRaisesRegex(CompatibilityError,'MP022.*STM32F767ZI'):
            convert(source, BANK, target='STM32F401RC')


if __name__ == '__main__':
    unittest.main()
