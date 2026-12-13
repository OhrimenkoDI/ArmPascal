"""H743VI clock-registers-h7 GPIO input and write-only BSRR translation."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from compat.frontend import CompatibilityError, original_location, translate
from compat.libraries import resolve_libraries
from compat.string_project import StringProject


TARGET = 'STM32H743VI'
CLOCK = ('clock-registers-h7',)
NAMES = {'gpiob_idr', 'gpioa_bsrr', 'gpioc_bsrr'}
READ = 'MikroCompat.__APCVolatileLoad32(@System.PLongWord($58020410)^)'
STORE = 'MikroCompat.__APCVolatileStore32(@System.PLongWord($%08X)^,%s)'
BRANCH = 'if (GPIOB_IDR and $200)=0 then GPIOC_BSRR:=$200 else GPIOA_BSRR:=$2000000;'


def convert(body, *, target=TARGET, libraries=CLOCK, declarations='', units=()):
    uses = 'uses Helper;' if units else ''
    source = f'program Probe; {uses} {declarations} var Sample:DWord;\nbegin\n  {body}\nend.'
    paths = ['Probe.mpas', *['Helper.mpas' for _ in units]]
    project = StringProject([source, *units], paths)
    return translate(source, paths[0], target=target, libraries=libraries, project_string_storage=project)


class H743GpioWords(unittest.TestCase):
    def test_masked_read_and_direct_writes_in_both_branches(self):
        for libraries in (CLOCK, ('timer-registers-h7', 'gpio-h7')):
            with self.subTest(libraries=libraries):
                code, _ = convert(BRANCH, libraries=libraries)
                self.assertIn(f'if ({READ} and $200)=0 then '+STORE % (0x58020818, '$200')+
                              ' else '+STORE % (0x58020018, '$2000000')+';', code)
                self.assertEqual(code.count('__APCVolatileLoad32'), 1)
                self.assertEqual(code.count('__APCVolatileStore32'), 2)
                self.assertNotIn('__APCVolatileUpdate', code)

    def test_direct_and_masked_reads_are_independent(self):
        code, _ = convert('Sample:=gpiob_idr; Sample:=GPIOB_IDR and 15;')
        self.assertIn('Sample:='+READ+'; Sample:='+READ+' and 15;', code)
        self.assertNotIn('__APCVolatileStore', code)

    def test_unsigned_literals_without_reads(self):
        for raw, expected in (('0','0'), ('4294967295','4294967295'), ('$FFFFFFFF','$FFFFFFFF'),
                              ('0x80000000','$80000000')):
            with self.subTest(raw=raw):
                code, _ = convert('gpioa_bsrr:='+raw+';')
                self.assertIn(STORE % (0x58020018, expected), code)
                self.assertNotIn('__APCVolatileLoad', code)

    def test_invalid_store_forms(self):
        for register in ('GPIOA_BSRR', 'GPIOC_BSRR'):
            for value in ('Sample', 'Mask', register+' or 1', '-1', '4294967296', '$100000000',
                          '0x100000000', '1.0', '1 shl 4', '(1)', '1+2', 'GPIOB_IDR'):
                with self.subTest(register=register, value=value), self.assertRaisesRegex(CompatibilityError, 'MP024'):
                    convert(register+':='+value+';', declarations='const Mask=1;')

    def test_access_directions_and_address_escape(self):
        for statement in ('GPIOB_IDR:=1;', 'Inc(GPIOB_IDR);', 'Sample:=@GPIOB_IDR;',
                          'Sample:=GPIOB_IDR.B0;', 'Sample:=GPIOA_BSRR;', 'Sample:=@GPIOC_BSRR;',
                          'GPIOC_BSRR.B1:=1;', 'Other.GPIOA_BSRR:=1;', 'Sample:=Other.GPIOB_IDR;'):
            with self.subTest(statement=statement), self.assertRaisesRegex(CompatibilityError, 'MP024'):
                convert(statement)

    def test_ownership_conflicts(self):
        for name in NAMES:
            with self.subTest(name=name), self.assertRaisesRegex(CompatibilityError, 'MP023'):
                convert(BRANCH, declarations='var '+name+': DWord;')
        for name in (*NAMES, 'System', 'MikroCompat'):
            unit = f'unit Helper; var {name}: DWord; implementation end.'
            with self.subTest(name=name), self.assertRaisesRegex(CompatibilityError, 'MP024'):
                convert(BRANCH, units=(unit,))
        with self.assertRaisesRegex(CompatibilityError, 'MP024'):
            convert(BRANCH, declarations='var System: Word;')
        with self.assertRaisesRegex(CompatibilityError, 'MP023'):
            convert('with Sample do begin '+BRANCH+' end;')

    def test_opt_in_and_target_isolation(self):
        owned, = resolve_libraries(CLOCK, TARGET)
        other, = resolve_libraries(CLOCK, 'STM32H723ZG')
        self.assertEqual(owned.names-other.names, NAMES)
        self.assertFalse(other.names & NAMES)
        for target, libraries in (('STM32H723ZG', CLOCK), (TARGET, ()), (TARGET, ('gpio-h7',))):
            with self.subTest(target=target, libraries=libraries):
                code, _ = convert(BRANCH, target=target, libraries=libraries)
                self.assertIn(BRANCH, code)
        code, _ = convert('Sample:=GPIOA_IDR; Sample:=GPIOE_IDR;')
        self.assertIn('@MikroClockRegistersH7.GPIOA_IDR', code)
        self.assertIn('@MikroClockRegistersH7.GPIOE_IDR', code)

    def test_comments_and_following_source_location(self):
        body = 'GPIOC_BSRR{one}:={two}0x200; MissingName:=0;'
        code, mapping = convert(body)
        self.assertIn('{one},{two}$200)', code)
        line = code.splitlines()[2]
        self.assertEqual(original_location(mapping, 3, line.index('MissingName')+1),
                         (3, body.index('MissingName')+3))


if __name__ == '__main__':
    unittest.main()
