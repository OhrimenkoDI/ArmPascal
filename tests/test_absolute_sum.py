import unittest
from compat.frontend import CompatibilityError, original_location, translate


class AbsoluteSumTests(unittest.TestCase):
    def test_numeric_literals_normalize_to_the_same_addresses(self):
        source=('program P; var a:Byte; absolute 0x2000F000+0; '
                'b:Word; absolute 536932352 + $2; '
                'c:DWord; absolute $2000F000+0xEC; '
                'd:Byte; absolute 0x2000F0EE +{comment} 1; begin Missing:=0; end.')
        code,mapping=translate(source,target='STM32F767ZI')
        for declaration in ('System.Byte absolute $2000F000;', 'System.Word absolute $2000F002;',
                            'System.LongWord absolute $2000F0EC;', 'System.Byte absolute $2000F0EF;'):
            self.assertIn(declaration,code)
        self.assertEqual(original_location(mapping,1,code.index('Missing')+1),(1,source.index('Missing')+1))

    def test_rejects_noncanonical_sums_and_unsafe_placements(self):
        invalid = ('0x2000F000+Offset','0x2000F000+1+1','0x2000F000-1','(0x2000F000+0)',
                   '0x2000F000+-1','0x2000F000+1.0','0x2000F000+1e0',
                   '0x2000F000+0x100000000','0x2000F000+1','0x2000F000+$F0','0x2000F000+$EE')
        for address in invalid:
            with self.subTest(address=address),self.assertRaisesRegex(CompatibilityError,'MP006'):
                translate(f'program P; const Offset=0; var a:DWord; absolute {address}; begin end.',target='STM32F767ZI')
        for source,target in (
                ('program P; var a:Word; absolute 0x2000F000+0; begin end.','STM32F401CC'),
                ('program P; var a:Word; absolute 0x2000F000+0; volatile; sfr; begin end.','STM32F767ZI'),
                ('program P; type T=record b:Word; end; var a:T; absolute 0x2000F000+0; begin end.','STM32F767ZI'),
                ('program P; procedure F; var a:Word; absolute 0x2000F000+0; begin end; begin end.','STM32F767ZI')):
            with self.subTest(source=source),self.assertRaisesRegex(CompatibilityError,'MP006'):
                translate(source,target=target)


if __name__ == '__main__':
    unittest.main()
