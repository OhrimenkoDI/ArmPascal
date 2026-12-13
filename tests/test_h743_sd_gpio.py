"""Public frontend contract for PC13 aliases in the H743 SD register profile."""
import unittest

from compat.frontend import CompatibilityError, translate


TARGET = 'STM32H743VI'
LIBS = ('sdmmc-registers-h743',)
# Expected positions are independent of the runtime's alias table.
CASES = (
    ('MODE130_GPIOC_MODER_bit', 'GPIOC_MODER', 26),
    ('MODE131_GPIOC_MODER_bit', 'GPIOC_MODER', 27),
    ('PUPD130_GPIOC_PUPDR_bit', 'GPIOC_PUPDR', 26),
    ('PUPD131_GPIOC_PUPDR_bit', 'GPIOC_PUPDR', 27),
)


def render(source, libraries=LIBS, target=TARGET):
    return translate(source, 'Probe.mpas', target=target, libraries=libraries)[0]


class SDGPIOTests(unittest.TestCase):
    def rejected(self, source, code):
        with self.assertRaises(CompatibilityError) as caught:
            render(source)
        self.assertEqual(caught.exception.code, code)
        self.assertIn('Probe.mpas(', str(caught.exception))

    def test_exact_accesses_for_each_alias(self):
        for name, register, bit in CASES:
            with self.subTest(name=name):
                output = render(f'program P; var X:Byte; begin {name}:=0; X:={name.swapcase()}; {name}:=1; end.')
                address = '@MikroClockRegistersH7.'+register.lower()
                load = f'MikroCompat.__APCVolatileLoad32({address})'
                store = f'MikroCompat.__APCVolatileStore32({address}, '
                mask = '$%X' % (1 << bit)
                self.assertEqual(output.count('__APCVolatileLoad32'), 3)
                self.assertEqual(output.count('__APCVolatileStore32'), 2)
                self.assertIn(f'{store}{load} and not System.LongWord({mask}))', output)
                self.assertIn(f'(({load} shr {bit}) and 1)', output)
                self.assertIn(f'{store}{load} or {mask})', output)
                self.assertNotIn(name.lower(), output.lower())

    def test_unrelated_profiles_do_not_claim_identifiers(self):
        for libs in ((), ('clock-registers-h7',), ('exti-registers-h743',)):
            with self.subTest(libs=libs):
                names = ','.join(name for name, _, _ in CASES)
                body = ' '.join(f'{name}:=1;' for name, _, _ in CASES)
                output = render(f'program P; var {names}:Byte; begin {body} end.', libs)
                self.assertIn(body, output)
                self.assertNotIn('__APCVolatile', output)

    def test_target_and_injected_unit(self):
        for chip in ('STM32H723ZG', 'STM32F401RC'):
            with self.subTest(chip=chip), self.assertRaisesRegex(ValueError, 'LIB001'):
                render('program P; begin MODE130_GPIOC_MODER_bit:=1; end.', target=chip)
        self.rejected('program P; uses MikroSDMMCRegistersH743; begin end.', 'MP023')

    def test_profile_reserves_names_in_all_declaration_contexts(self):
        for name, register, bit in CASES:
            for source in (
                    f'program {name}; begin end.',
                    f'unit Other; var {name}:Byte; implementation end.',
                    f'program P; var {name}:Byte; begin {name}:=1; end.',
                    f'program P; var {register}:DWord; begin {name}:=1; end.',
                    f'program P; const {name}=1; begin end.',
                    f'program P; procedure F({name.swapcase()}:Byte); begin {name}:=1; end; begin end.',
                    f'program P; procedure F; var {name}:Byte; begin {name}:=1; end; begin end.',
                    f'program P; var {name}:sbit at {register}.B{bit}; begin {name}:=1; end.',
                    f'program P; var {name}:sbit at GPIOD_MODER.B8; begin {name}:=1; end.',
                    f'program P; type T=({name},B); begin end.',
                    f'program P; type T=record {name}:Byte; end; begin end.',
                    f'program P; type T=record F:Byte; end; var R:T; begin with R do begin {name}:=1; end; end.'):
                with self.subTest(source=source):
                    self.rejected(source, 'MP023')

    def test_unsupported_accesses(self):
        for name, _, _ in CASES:
            for statement in (f'{name}:=2', f'{name}:=X', f'{name}:=not {name}',
                              f'U.{name}:=1', f'Consume(@{name})', f'X:={name}+1'):
                with self.subTest(statement=statement):
                    self.rejected(f'program P; var X:Byte; begin {statement}; end.', 'MP022')

    def test_explicit_alias_policy(self):
        for register in ('GPIOC_MODER', 'GPIOC_PUPDR'):
            for bit in (25, 26, 27, 28):
                source = f'program P; var Flag:sbit at {register}.B{bit}; begin Flag:=1; end.'
                with self.subTest(register=register, bit=bit):
                    if bit in (26, 27):
                        output = render(source)
                        self.assertIn('@MikroClockRegistersH7.'+register, output)
                        self.assertIn('or $%X' % (1 << bit), output)
                    else:
                        self.rejected(source, 'MP022')


if __name__ == '__main__':
    unittest.main()
