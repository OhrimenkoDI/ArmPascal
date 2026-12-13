"""Frontend and linker-script contracts for uninitialized bank storage."""
from itertools import combinations
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from compat.frontend import CompatibilityError, translate
from compat.ram_sections import linker_script, placements


H7, F7 = 'STM32H743VI', 'STM32F767ZI'
BANKS = ('axi', 'd2', 'd3')


class BankSectionTests(unittest.TestCase):
    def test_section_names_distinguish_units_and_objects(self):
        for bank in BANKS:
            for unit in ('StoreOne', 'StoreTwo'):
                with self.subTest(bank=bank, unit=unit):
                    declarations = ''.join(
                        f"var {name}:array[0..36] of Byte; section '.apc.sram_{bank}'; "
                        for name in ('First', 'Second'))
                    source = f'unit {unit}; {declarations} implementation end.'
                    code, info = translate(source, target=H7)
                    self.assertEqual(info['sramSections'], [bank])
                    self.assertEqual(re.findall(r"section '([^']+)'", code), [
                        f'.bss.apc.sram_{bank}.{unit.lower()}.{name}' for name in ('first', 'second')])

    def test_linker_claims_inputs_before_default_bss_even_without_axi(self):
        for count in range(1, len(BANKS)+1):
            for banks in combinations(BANKS, count):
                with self.subTest(banks=banks):
                    script = linker_script(banks, H7)
                    self.assertTrue(script.rstrip().endswith('INSERT BEFORE .bss;'))
                    self.assertNotIn('INSERT AFTER', script)
                    for bank in BANKS:
                        section = '.apc.sram_'+bank
                        if bank not in banks:
                            self.assertNotIn(section, script)
                            continue
                        destination = 'ram' if bank == 'axi' else 'apc_ram_'+bank
                        match = re.search(re.escape(section)+r' \(NOLOAD\)([^}]+)\}\s*>\s*(\w+)', script)
                        self.assertIsNotNone(match, section)
                        self.assertEqual(match[2], destination)
                        self.assertIn('KEEP(*(.bss'+section+'.*))', match[1])
                        self.assertIn('ALIGN(32)', match[1])
                        if bank == 'axi':
                            self.assertIn('SUBALIGN(32)', match[1])

    def test_f767_retains_dtcm_layout_below_first_reservation(self):
        source = "program Probe; var Buffer:DWord; section '.apc.sram_dtcm'; begin end."
        code, info = translate(source, target=F7)
        self.assertIn("section '.apc.sram_dtcm'", code)
        self.assertEqual(info['sramSections'], ['dtcm'])
        script = linker_script(['dtcm'], F7, (0x2000F004,))
        self.assertIn('ORIGIN = 0x20000000, LENGTH = 0xf000', script)
        self.assertIn('*(.apc.sram_dtcm)', script)
        self.assertTrue(script.rstrip().endswith('INSERT AFTER .bss;'))

    def test_reject_unsupported_declarations_and_wrong_target(self):
        for bank in BANKS:
            suffix = f"; section '.apc.sram_{bank}';"
            for target, fragment in ((H7, 'var A,B:Byte'+suffix), (H7, 'var A:Byte=1'+suffix),
                                     (H7, 'procedure P; var A:Byte'+suffix+' begin end;'),
                                     (F7, 'var A:Byte'+suffix)):
                with self.subTest(bank=bank, target=target, fragment=fragment):
                    with self.assertRaisesRegex(CompatibilityError, 'RAM001'):
                        translate('program Bad; '+fragment+' begin end.', target=target)
        with self.assertRaisesRegex(ValueError, 'RAM001'):
            linker_script(['d2', 'dtcm'], H7)

    def test_reject_bad_linked_ranges(self):
        for bank, base, size in (('d2', 0x30000000, 0x48000), ('d3', 0x38000000, 0x10000)):
            for offset in (1, size+32):
                symbols = {f'__apc_{bank}_start': base, f'__apc_{bank}_end': base+offset}
                with self.subTest(bank=bank, offset=offset), self.assertRaisesRegex(ValueError, 'RAM002'):
                    placements([bank], symbols, H7)


if __name__ == '__main__':
    unittest.main()
