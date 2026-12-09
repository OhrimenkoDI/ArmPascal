import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject


OWNER = ('unit PinBank; var SourceFive:sbit at GPIOD_ODR.15; SourceTwo:sbit at GPIOB_ODR.9; '
         'SourceThree:sbit at GPIOA_ODR.15; implementation end.')
SOURCE = ('program Probe; uses PinBank; var Five:sbit at SourceFive; Two:sbit at SourceTwo; '
          'Three:sbit at SourceThree; Value:DWord; '
          'begin Five:=1; Two:=0; Three:=1; Value:=Two; end.')


def convert(source=SOURCE, units=(OWNER,), target='STM32F767ZI'):
    paths = ['Probe.mpas', *(f'Unit{index}.mpas' for index in range(len(units)))]
    storage = StringProject([source, *units], paths)
    return translate(source, paths[0], target=target, project_string_storage=storage)


class ImportedGPIOAliasTests(unittest.TestCase):
    def test_exact_f767_output_pins_and_mask_indices(self):
        code, mapping = convert()
        self.assertTrue(mapping['requiresGPIO'])
        self.assertIn('APCWriteGPIOBit($40020C14, 15, $1)',code)
        self.assertIn('APCWriteGPIOBit($40020414, 9, $0)',code)
        self.assertIn('APCWriteGPIOBit($40020014, 15, $1)',code)
        self.assertIn('Value:=APCReadGPIOBit($40020414, 9)',code)

    def test_not_a_generic_gpio_import_or_a_chain_of_imports(self):
        for original, replacement in (
            ('GPIOD_ODR.15','GPIOD_ODR.14'), ('GPIOB_ODR.9','GPIOB_IDR.9'),
            ('GPIOA_ODR.15','GPIOC_ODR.15'), ('SourceFive:sbit at GPIOD_ODR.15;',
             'DirectFive:sbit at GPIOD_ODR.15; SourceFive:sbit at DirectFive;'),
        ):
            with self.subTest(replacement=replacement), self.assertRaisesRegex(CompatibilityError,'MP022.*verified F767'):
                convert(units=(OWNER.replace(original,replacement),))
        with self.assertRaisesRegex(CompatibilityError,'MP022.*verified F767'):
            convert('program Probe; uses PinBank; var Two:sbit at SourceTwo; begin Two:=1; end.',
                    ('unit PinBank; var SourceTwo:sbit at GPIOB_ODR.9; implementation end.',),
                    target='STM32F401RC')

    def test_verified_alias_does_not_open_another_gpio_output(self):
        owner = OWNER.replace('implementation', 'OtherPin:sbit at GPIOC_ODR.15; implementation')
        self.assertIn('APCWriteGPIOBit($40020C14, 15, $1)',convert(units=(owner,))[0])
        source = SOURCE.replace('Value:DWord;', 'Value:DWord; Extra:sbit at OtherPin;')
        for statement in ('Value:=Extra;', 'Extra:=1;'):
            with self.subTest(statement=statement), self.assertRaisesRegex(CompatibilityError,'MP022.*verified F767'):
                convert(source.replace('Value:=Two;',statement), (owner,))

    def test_one_visible_owner_without_local_shadow(self):
        for source, units in (
            (SOURCE.replace('PinBank;', 'PinBank, Other;'),
             (OWNER,'unit Other; const SourceFive=0; implementation end.')),
            (SOURCE.replace('var Five:', 'var SourceFive:Byte; Five:'), (OWNER,)),
            (SOURCE.replace('PinBank;', 'Forwarder;'),
             (OWNER,'unit Forwarder; uses PinBank; implementation end.')),
            (SOURCE, (OWNER.replace('var ', 'implementation var ').replace('; implementation end.', '; end.'),)),
        ):
            with self.subTest(source=source,units=units), self.assertRaisesRegex(CompatibilityError,'MP022.*verified F767'):
                convert(source, units)

    def test_verified_local_aliases_can_be_used_outside_bounded_with(self):
        source = SOURCE.replace('var Five:', 'type TState=record Num:Word; end; var State:TState; Five:')
        source = source.replace('Two:=0;', 'with State do begin Num:=3; end; Two:=0;')
        code, _ = convert(source)
        self.assertIn('APCWriteGPIOBit($40020C14, 15, $1); with State do begin Num:=3; end;',code)
        self.assertIn('APCWriteGPIOBit($40020414, 9, $0)',code)

    def test_unverified_scope_or_alias_stays_guarded(self):
        source = SOURCE.replace('var Five:', 'type TState=record Num:Word; end; var State:TState; Five:')
        with self.assertRaisesRegex(CompatibilityError,'MP022.*bounded named WITH'):
            convert(source.replace('Two:=0;', 'with State do Num:=3; Two:=0;'))
        with self.assertRaisesRegex(CompatibilityError,'MP022.*verified imported F767'):
            convert(source.replace('at SourceFive','at GPIOD_ODR.15')
                    .replace('Two:=0;', 'with State do begin Num:=3; end; Two:=0;'))
        with self.assertRaisesRegex(CompatibilityError,'MP022.*Imported sbit in WITH'):
            convert(source.replace('Two:=0;', 'with State do begin SourceTwo:=0; end; Two:=0;'))

    def test_with_keeps_its_existing_guard(self):
        source = SOURCE.replace('begin Five:=1;', 'begin with State do begin Five:=1; end;')
        with self.assertRaisesRegex(CompatibilityError,'MP022.*WITH'):
            convert(source)


if __name__ == '__main__':
    unittest.main()
