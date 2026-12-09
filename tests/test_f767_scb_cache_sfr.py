from pathlib import Path
import tempfile
import unittest

from compat.fixes import prepare_fixed_sources
from compat.frontend import CompatibilityError, translate
from compat.project import read_source
from compat.scb_cache_sfr_f767 import FIX, TARGET, verify_project


ROOT = Path(__file__).resolve().parents[1]
HAL = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet/HAL_STM32F7xx.mpas'


@unittest.skipUnless(HAL.is_file(),'GOZ-Window snapshot is not installed')
class SCBCacheSFRTests(unittest.TestCase):
    def setUp(self):
        source = read_source(HAL)[0]
        self.source = source
        _, _, self.applied = prepare_fixed_sources([HAL],[source],(FIX,))
        first = source.index(' SCB_CCSIDR   : dword;')
        last = source.index('\r\n', source.index(' SCB_BPIALL   : dword;'))
        self.block = 'unit HAL_STM32F7xx;\r\nvar\r\n'+source[first:last]+'\r\n'

    def test_digest_target_and_companion_dwt_option(self):
        fixed, edits, applied = prepare_fixed_sources([HAL],[self.source],(FIX,'goz-window-dwt'))
        self.assertEqual(fixed,[self.source])
        self.assertFalse(edits)
        self.assertEqual(verify_project([HAL],fixed,applied,TARGET),str(HAL))
        with self.assertRaisesRegex(ValueError,'requires STM32F767ZI'):
            verify_project([HAL],[self.source],self.applied,'STM32H743VI')
        bad = self.source.replace('0xE000ED80','0xE000ED7C',1)
        with self.assertRaisesRegex(ValueError,'requires the DWord declaration of SCB_CCSIDR'):
            verify_project([HAL],[bad],self.applied,TARGET)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/HAL.name
            path.write_bytes(HAL.read_bytes()+b' ')
            with self.assertRaisesRegex(ValueError,'FIX001.*goz-window-scb-cache-sfr'):
                prepare_fixed_sources([path],[read_source(path)[0]],(FIX,))

    def test_direction_address_and_bit_guards(self):
        bad_statements = (
            ('SCB_CCSIDR:=0;', 'SCB_CCSIDR is read-only'),
            ('Readback:=SCB_ICIALLU;', 'SCB_ICIALLU is write-only'),
            ('Readback:=SCB_DCISW;', 'SCB_DCISW is write-only'),
            ('Readback:=SCB_DCCISW;', 'SCB_DCCISW is write-only'),
            ('Readback:=@SCB_CSSELR;', 'cannot expose or qualify'),
            ('SCB_CSSELR.B1:=1;', 'unsupported use of SCB_CSSELR'),
            ('SCB_CSSELR.B0:=0;', 'unsupported use of SCB_CSSELR'),
            ('SCB_BPIALL:=0;', 'cannot use the unbound SCB_BPIALL'),
            ('Readback:=SCB_Reserved;', 'cannot use the unbound SCB_RESERVED'),
            ('Exposed(SCB_CSSELR);', 'unsupported use of SCB_CSSELR'),
        )
        for statement, diagnostic in bad_statements:
            source = self.block+f'var Readback:DWord; implementation begin {statement} end.'
            with self.subTest(statement=statement), self.assertRaisesRegex(ValueError,diagnostic):
                verify_project([HAL],[source],self.applied,TARGET)

    def test_external_alias_and_unsupported_cache_call_are_diagnostics(self):
        for statement, diagnostic in (('Readback:=SCB_CCSIDR;', 'register aliases outside'),
                                      ('SCB_DisableDCache;', 'separately verified cache sequence'),
                                      ('SCB_EnableICache;', 'separately verified cache sequence')):
            other=f'unit Other; implementation begin {statement} end.'
            with self.subTest(statement=statement), self.assertRaisesRegex(ValueError,diagnostic):
                verify_project([HAL,Path('Other.mpas')],[self.source,other],self.applied,TARGET)
        own=self.block+'implementation procedure Unexpected; begin SCB_DisableDCache; end; end.'
        with self.assertRaisesRegex(ValueError,'separately verified cache sequence'):
            verify_project([HAL],[own],self.applied,TARGET)

    def test_five_references_and_selector_are_lowered_without_other_access(self):
        source=(self.block+'var Readback:DWord; implementation procedure Check; begin '
                'SCB_CSSELR.B1:=0; Readback:=SCB_CCSIDR; SCB_ICIALLU:=0; end; end.')
        with self.assertRaisesRegex(CompatibilityError,'MP005'):
            translate(source,target=TARGET)
        generated,_=translate(source,target=TARGET,legacy_scb_cache_sfr=True)
        self.assertEqual(generated.count('System.LongWord absolute'),5)
        self.assertIn('SCB_CSSELR := SCB_CSSELR and System.LongWord($FFFFFFFD);',generated)
        self.assertNotIn('absolute $E000EF54',generated)
        self.assertNotIn('absolute $E000EF78',generated)
        self.assertEqual(generated.count('{$OPTIMIZATION NOCSE}'),1)
        invalid=source.replace('var Readback:DWord;', 'var Other:DWord; absolute 0xE000EF6C; volatile; sfr; far; Readback:DWord;')
        with self.assertRaisesRegex(CompatibilityError,'MP005'):
            translate(invalid,target=TARGET,legacy_scb_cache_sfr=True)
