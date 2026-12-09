import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject


OWNER = 'unit RamOwner; var Flags:DWord; Correction:sbit at Flags.B0; implementation end.'
PREFIX = ('program Probe; uses RamOwner; type TState=record Num:word; end; '
          'var State:TState; ')
BODY = 'Correction:=1; with State do begin Num:=3; end; Correction:=0;'


def convert(prefix=PREFIX, body=BODY, units=(OWNER,)):
    source = prefix+'begin '+body+' end.'
    paths = ['Probe.mpas', *(f'Unit{index}.mpas' for index in range(len(units)))]
    storage = StringProject([source, *units], paths)
    return translate(source, paths[0], target='STM32F767ZI', project_string_storage=storage)


class RamWithScopeTests(unittest.TestCase):
    def test_imported_ram_bit_before_and_after_a_bounded_with(self):
        code, mapping = convert()
        self.assertIn('APCWriteRAMBit(System.PtrUInt(@RamOwner.Flags), 32, 0, $1)',code)
        self.assertIn('APCWriteRAMBit(System.PtrUInt(@RamOwner.Flags), 32, 0, $0)',code)
        self.assertTrue(mapping['requiresRAMBits'])
        self.assertFalse(mapping['requiresGPIO'])

    def test_inside_and_unbounded_with_keep_their_guard(self):
        for body in ('with State do begin Correction:=1; end;',
                     'with State do begin if Enabled then begin Correction:=1; end; end;',
                     'with State do Num:=3; Correction:=1;'):
            with self.subTest(body=body), self.assertRaisesRegex(CompatibilityError,'MP022.*WITH'):
                convert(body=body)

    def test_no_new_gpio_or_absolute_scope_permission(self):
        for owner in (OWNER.replace('Flags.B0','GPIOA_ODR.15'),
                      OWNER.replace('Flags:DWord;', 'Flags:DWord; absolute 0x2000F000;')):
            with self.subTest(owner=owner), self.assertRaisesRegex(CompatibilityError,'MP022.*ordinary F767 RAM'):
                convert(units=(owner,))

    def test_keep_public_conflict_and_qualifier_shadow_checks(self):
        with self.assertRaisesRegex(CompatibilityError,'MP022.*conflicts with another public'):
            convert(prefix=PREFIX.replace('uses RamOwner;', 'uses RamOwner, Other;'),
                    units=(OWNER,'unit Other; const Correction=0; implementation end.'))
        with self.assertRaisesRegex(CompatibilityError,'MP022.*owner is shadowed'):
            convert(prefix=PREFIX.replace('uses RamOwner;', 'uses RamOwner, Other;'),
                    units=(OWNER,'unit Other; var RamOwner:Byte; implementation end.'))
        with self.assertRaisesRegex(CompatibilityError,'MP022.*shadowed by a local declaration'):
            convert(prefix=PREFIX+' RamOwner:Byte; ')


if __name__ == '__main__':
    unittest.main()
