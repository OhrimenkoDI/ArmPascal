"""Translation-only contract for STM32H743 bank 2 register access."""
import unittest

from compat.frontend import CompatibilityError, translate


TARGET = 'STM32H743VI'
LIBS = ('flash-registers-h743',)
WORDS = ('FLASH_SR2', 'FLASH_CR2', 'FLASH_KEYR2', 'FLASH_CCR2')
RW_BITS = {'PG2_bit': 1, 'SER2_bit': 2, 'SNB20_bit': 8, 'SNB21_bit': 9, 'SNB22_bit': 10}
SET_BITS = {'LOCK2_bit': 0, 'START2_bit': 7}
STATUS_BITS = {'QW2_bit': 2}
NAMES = (*WORDS, *RW_BITS, *SET_BITS, *STATUS_BITS)
DECLS = 'const Clear=$10000; var V:DWord; B:Byte;'
UNIT = 'MikroFlashRegistersH743'


def render(source, libraries=LIBS, target=TARGET):
    return translate(source, 'Probe.mpas', target=target, libraries=libraries)[0]


def program(statement, declarations=DECLS):
    return f'program P; {declarations} begin {statement}; end.'


def load(register):
    return f'MikroCompat.__APCVolatileLoad32(@{UNIT}.{register})'


def store(register, value):
    return f'MikroCompat.__APCVolatileStore32(@{UNIT}.{register},{value})'


class FlashRegistersTests(unittest.TestCase):
    def rejected(self, source, code):
        with self.assertRaises(CompatibilityError) as caught:
            render(source)
        self.assertEqual(caught.exception.code, code)
        self.assertIn('Probe.mpas(', str(caught.exception))

    def translated(self, statement, expected):
        # Check both the expression and the absence of duplicate accesses.
        output = render(program(statement))
        for operation in ('__APCVolatileLoad32', '__APCVolatileStore32'):
            self.assertEqual(output.count(operation), expected.count(operation))
        self.assertIn(''.join(expected.lower().split()), ''.join(output.lower().split()))

    def test_status_reads(self):
        read = load('FLASH_SR2')
        self.translated('V:=flash_sr2', f'V:={read}')
        self.translated('V:=FLASH_SR2 and $10000', f'V:={read} and $10000')
        self.translated('if (FLASH_SR2 and Clear) <> 0 then V:=0',
                        f'if ({read} and Clear) <> 0 then V:=0')

    def test_single_word_writes(self):
        for register, values in (('FLASH_CCR2', ('0', '$1FEF0000', '65536', 'Clear')),
                                 ('FLASH_KEYR2', ('17', '$FFFFFFFF', '4294967295', 'Clear'))):
            for value in values:
                with self.subTest(register=register, value=value):
                    self.translated(f'{register.lower()}:={value}', store(register, value))

    def test_every_clear_bit(self):
        for bit in range(32):
            mask = 1 << bit
            literal = '$%X' % mask
            statement = 'FLASH_CCR2:=' + literal
            with self.subTest(bit=bit):
                if mask & 0x1FEF0000:
                    self.translated(statement, store('FLASH_CCR2', literal))
                else:
                    self.rejected(program(statement), 'MP024')
                    self.rejected(program('FLASH_CCR2:=Mask', f'const Mask={literal};'), 'MP024')
        self.rejected(program('FLASH_CCR2:=$1FFF0000'), 'MP024')

    def test_unsupported_raw_access(self):
        for statement in ('V:=FLASH_CR2', 'FLASH_CR2:=0', 'FLASH_SR2:=V',
                          'V:=FLASH_SR2 or Clear', 'V:=FLASH_SR2.B0', 'V:=FLASH_SR2+1',
                          'V:=FLASH_CCR2', 'V:=FLASH_KEYR2', 'U.FLASH_CCR2:=$10000'):
            with self.subTest(statement=statement):
                self.rejected(program(statement), 'MP024')
        for name in WORDS:
            with self.subTest(name=name):
                self.rejected(program(f'Consume(@{name})'), 'MP024')

    def test_write_operands(self):
        for name in ('FLASH_KEYR2', 'FLASH_CCR2'):
            for operand in ('V', 'Unknown', 'Clear+1', '-1', '4294967296', '$100000000'):
                with self.subTest(name=name, operand=operand):
                    self.rejected(program(f'{name}:={operand}'), 'MP024')
            for decl in ('const Clear=1 shl 16;', 'const Raw=$10000; Clear=Raw;',
                         'const Clear:DWord=$10000;', 'const Clear=4294967296;'):
                with self.subTest(name=name, declaration=decl):
                    self.rejected(program(f'{name}:=Clear', decl), 'MP024')
            for decl in ('procedure Q; const Clear=$10000;',
                         'const Clear=$10000; procedure Q(Clear:DWord);',
                         'const Clear=$10000; procedure Q; var Clear:DWord;'):
                with self.subTest(name=name, declaration=decl):
                    self.rejected(f'program P; {decl} begin {name}:=Clear; end; begin end.', 'MP024')

    def test_bit_reads(self):
        for name, bit in {**RW_BITS, 'LOCK2_bit': 0, **STATUS_BITS}.items():
            register = 'FLASH_SR2' if name in STATUS_BITS else 'FLASH_CR2'
            with self.subTest(name=name):
                self.translated(f'B:={name.swapcase()}', f'B:=(({load(register)} shr {bit}) and 1)')
        for statement in ('B:=START2_bit', 'if START2_bit then V:=0'):
            with self.subTest(statement=statement):
                self.rejected(program(statement), 'MP022')

    def test_bit_writes(self):
        read = load('FLASH_CR2')
        for name, bit in {**RW_BITS, **SET_BITS}.items():
            mask = '$%X' % (1 << bit)
            with self.subTest(name=name):
                self.translated(f'{name}:=1', store('FLASH_CR2', f'{read} or {mask}'))
                if name in RW_BITS:
                    value = f'{read} and not System.LongWord({mask})'
                    self.translated(f'{name}:=0', store('FLASH_CR2', value))
                else:
                    self.rejected(program(f'{name}:=0'), 'MP022')
                for operand in ('2', 'B', 'not B'):
                    self.rejected(program(f'{name}:={operand}'), 'MP022')
        for value in ('0', '1'):
            self.rejected(program(f'QW2_bit:={value}'), 'MP022')

    def test_profile_name_protection(self):
        for name in NAMES:
            for decl in (f'var {name.swapcase()}:Byte;', f'procedure Q({name}:DWord); begin end;',
                         f'type R=record {name}:Byte; end;', f'type E=(A,{name});'):
                with self.subTest(declaration=decl):
                    self.rejected(f'program P; {decl} begin end.', 'MP023')
        self.rejected(f'program P; uses {UNIT}; begin end.', 'MP023')
        self.rejected(f'program P; var {UNIT}:DWord; begin end.', 'MP023')

    def test_unresolved_or_shadowed_dependencies(self):
        for decl in ('uses Missing;', 'var System:Byte;', 'var MikroCompat:Byte;'):
            with self.subTest(declaration=decl):
                self.rejected(program('FLASH_KEYR2:=17', decl), 'MP024')

    def test_profile_scope(self):
        for chip in ('STM32H723ZG', 'STM32F401RC'):
            with self.subTest(chip=chip), self.assertRaisesRegex(ValueError, 'LIB001'):
                render(program('V:=FLASH_SR2'), target=chip)
        body = ' '.join(f'{name}:=1;' for name in NAMES)
        for libs in ((), ('clock-registers-h7',), ('sdmmc-registers-h743',)):
            with self.subTest(libs=libs):
                output = render(f'program P; var {",".join(NAMES)}:Byte; begin {body} end.', libs)
                self.assertIn(body, output)
                self.assertNotIn('__APCVolatile', output)


if __name__ == '__main__':
    unittest.main()
