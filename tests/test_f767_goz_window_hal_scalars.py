from pathlib import Path
import tempfile
import unittest

from compat.fixes import prepare_fixed_sources
from compat.frontend import tokenize
from compat.goz_window_hal_scalar_constants import FIX, TARGET, lower, source_for_target
from compat.project import read_source


ROOT = Path(__file__).resolve().parents[1]
HAL = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet/HAL_STM32F7xx.mpas'


@unittest.skipUnless(HAL.is_file(),'GOZ-Window snapshot is not installed')
class GozWindowHALScalarTests(unittest.TestCase):
    def test_only_constants_used_by_other_initializers_are_normalized(self):
        source=read_source(HAL)[0]
        tokens=[t for t in tokenize(source) if t.kind not in ('comment','space')]
        edits, converted=lower(tokens)
        self.assertEqual(len(converted),539)
        self.assertEqual(len(edits),3*len(converted))
        self.assertIn('periph_base',converted)
        self.assertNotIn('scb_dccisw_way_msk',converted)
        self.assertIn('System.Word(',{text for _,_,text in edits})
        self.assertIn('System.LongWord(',{text for _,_,text in edits})
        with self.assertRaisesRegex(ValueError,'FIX001.*value-only'):
            lower(tokens+list(tokenize('@PERIPH_BASE')))

    def test_fix_applies_in_frontend_and_preserves_early_hal_edits(self):
        source=read_source(HAL)[0]
        preprocessed, edits, applied=prepare_fixed_sources([HAL],[source],('goz-window-move',FIX))
        self.assertNotEqual(preprocessed[0],source)
        self.assertEqual(len(preprocessed[0]),len(source))
        self.assertEqual(edits,{})
        self.assertEqual(source_for_target(applied,TARGET),str(HAL))
        with self.assertRaisesRegex(ValueError,'FIX001.*requires STM32F767ZI'):
            source_for_target(applied,'STM32F401RC')

    def test_other_hal_snapshot_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            different=Path(temporary)/HAL.name
            different.write_bytes(HAL.read_bytes()+b' ')
            with self.assertRaisesRegex(ValueError,'FIX001.*unchanged HAL_STM32F7xx'):
                prepare_fixed_sources([different],[read_source(different)[0]],(FIX,))


if __name__=='__main__':
    unittest.main()
