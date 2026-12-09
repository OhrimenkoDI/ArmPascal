from pathlib import Path
import tempfile
import unittest

from compat.eth_mmio_f767 import AERO_FIX, FIX, SHUTTLE_FIX, TARGET, verify_project
from compat.fixes import prepare_fixed_sources
from compat.frontend import CompatibilityError, translate
from compat.project import read_source


ROOT = Path(__file__).resolve().parents[1]
ETHERNET = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet'
SOURCES = [ETHERNET/name for name in ('HAL_Ethernet.mpas','Drv_Ethernet.mpas','HAL_STM32F7xx.mpas')]


@unittest.skipUnless(all(path.is_file() for path in SOURCES),'GOZ-Window snapshot is not installed')
class EthernetMMIOTests(unittest.TestCase):
    def setUp(self):
        self.texts = [read_source(path)[0] for path in SOURCES]

    def test_exact_sources_compose_with_ether_address_copies(self):
        fixed, remaining, applied = prepare_fixed_sources(
            SOURCES,self.texts,(FIX,'goz-window-ether-addresses','goz-window-fillchar'))
        self.assertFalse(remaining)
        row, = [fix for fix in applied if fix['id'] == FIX]
        self.assertEqual(set(row['requirements']),{str(path) for path in SOURCES[1:]})
        roles = verify_project(SOURCES,fixed,applied,TARGET)
        self.assertEqual(roles,{str(SOURCES[0]):'registers',str(SOURCES[1]):'driver'})
        self.assertEqual([len(text) for text in fixed],[len(text) for text in self.texts])
        self.assertEqual(fixed[0],self.texts[0])

    def test_shuttle_driver_has_its_own_exact_profile(self):
        ethernet = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Shuttle/Ethernet'
        paths = [ethernet/path.name for path in SOURCES]
        if not all(path.is_file() for path in paths):
            self.skipTest('GOZ-Shuttle snapshot is not installed')
        texts = [read_source(path)[0] for path in paths]
        fixed, remaining, applied = prepare_fixed_sources(paths,texts,(SHUTTLE_FIX,'ether-address-copies'))
        self.assertFalse(remaining)
        self.assertEqual(verify_project(paths,fixed,applied,TARGET),
                         {str(paths[0]):'registers',str(paths[1]):'driver'})
        self.assertEqual(paths[0].read_bytes(),SOURCES[0].read_bytes())
        self.assertEqual(paths[2].read_bytes(),SOURCES[2].read_bytes())
        with self.assertRaisesRegex(ValueError,'FIX001.*goz-shuttle-ether-mmio'):
            prepare_fixed_sources([paths[0],SOURCES[1],paths[2]],
                                  [texts[0],self.texts[1],texts[2]],(SHUTTLE_FIX,))
        with self.assertRaisesRegex(ValueError,'FIX001.*goz-window-ether-mmio'):
            prepare_fixed_sources(paths,texts,(FIX,))

    def test_aero_uses_the_same_register_layout_with_its_own_driver(self):
        ethernet = ROOT/'legacy-snapshots/autonomy-20261206/Aero15t/Ethernet'
        paths = [ethernet/path.name for path in SOURCES]
        if not all(path.is_file() for path in paths):
            self.skipTest('Aero15t snapshot is not installed')
        texts = [read_source(path)[0] for path in paths]
        fixed, remaining, applied = prepare_fixed_sources(paths,texts,(AERO_FIX,'ether-address-copies'))
        self.assertFalse(remaining)
        self.assertEqual(verify_project(paths,fixed,applied,TARGET),
                         {str(paths[0]):'registers',str(paths[1]):'driver'})
        self.assertEqual(paths[0].read_bytes(),SOURCES[0].read_bytes())
        self.assertEqual(paths[2].read_bytes(),SOURCES[2].read_bytes())
        with self.assertRaisesRegex(ValueError,'FIX001.*aero15t-ether-mmio'):
            prepare_fixed_sources(SOURCES,self.texts,(AERO_FIX,))

    def test_wrong_digest_missing_or_duplicate_source_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            changed = Path(temp)/SOURCES[0].name
            changed.write_bytes(SOURCES[0].read_bytes()+b' ')
            cases = (
                [changed,*SOURCES[1:]], SOURCES[1:], [*SOURCES,SOURCES[0]],
            )
            for paths in cases:
                with self.subTest(paths=paths), self.assertRaisesRegex(ValueError,'FIX001.*goz-window-ether-mmio'):
                    prepare_fixed_sources(paths,[read_source(path)[0] for path in paths],(FIX,))

    def test_invalid_prepared_shape_and_target_are_rejected(self):
        _, _, applied = prepare_fixed_sources(SOURCES,self.texts,(FIX,))
        with self.assertRaisesRegex(ValueError,'FIX001.*requires STM32F767ZI'):
            verify_project(SOURCES,self.texts,applied,'STM32F401RC')
        cases = (
            (0,'absolute ETH;','absolute ETH_MAC_BASE;','requires mmETH'),
            (0,'MACCR                        : DWord;','MACCR                        : Word;','register layout'),
            (1,':= @mmETH;',':= @mmETH.MACCR;','sole Drv_Ethernet binding'),
            (2,'ETH                             : DWord   = AHB1PERIPH_BASE + 0x8000;',
               'ETH                             : DWord   = AHB1PERIPH_BASE + 0x9000;','proven ETH address'),
        )
        for i, original, changed, diagnostic in cases:
            self.assertIn(original,self.texts[i])
            texts = self.texts.copy()
            texts[i] = texts[i].replace(original,changed,1)
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError,diagnostic):
                verify_project(SOURCES,texts,applied,TARGET)
        with self.assertRaisesRegex(ValueError,'outside the proven binding'):
            verify_project([*SOURCES,Path('Other.mpas')],[*self.texts,'unit Other; const P=@mmETH; implementation end.'],
                           applied,TARGET)

    def test_option_is_required_and_only_affects_authorized_hal(self):
        with self.assertRaisesRegex(CompatibilityError,'MP005'):
            translate(self.texts[0],target=TARGET)
        with self.assertRaisesRegex(ValueError,'FIX001.*authorized Ethernet module'):
            translate(self.texts[0],target='STM32H743ZI',ethernet_mmio_role='registers')
        plain, _ = translate('unit Other; implementation end.',target=TARGET)
        self.assertNotIn('NOCSE',plain)
