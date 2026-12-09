from pathlib import Path
import tempfile
import unittest

from compat.fixes import prepare_fixed_sources
from compat.frontend import tokenize
from compat.goz_window_hal_rcc import FIX, TARGET, lower, source_for_target
from compat.project import read_source


ROOT = Path(__file__).resolve().parents[1]
HAL = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet/HAL_STM32F7xx.mpas'


@unittest.skipUnless(HAL.is_file(),'GOZ-Window snapshot is not installed')
class GozWindowHALRCCTests(unittest.TestCase):
    def setUp(self):
        self.source=read_source(HAL)[0]

    def test_sites_and_target(self):
        _,_,applied=prepare_fixed_sources([HAL],[self.source],(FIX,))
        self.assertEqual(source_for_target(applied,TARGET),str(HAL))
        with self.assertRaisesRegex(ValueError,'FIX001.*requires STM32F767ZI'):
            source_for_target(applied,'STM32F401RC')
        edits=lower([t for t in tokenize(self.source) if t.kind not in ('comment','space')])
        self.assertEqual(sum('EnableClock' in change for _,_,change in edits),11)
        self.assertEqual(sum('UpdateClockRegister' in change for _,_,change in edits),12)

    def test_unverified_address_use_is_rejected(self):
        source=self.source.replace('RCC_AHB1ENR.GPIOAEN := 1;', 'RCC_AHB1ENR.GPIOAEN := 0;')
        with self.assertRaisesRegex(ValueError,'FIX001.*gpioaen'):
            lower([t for t in tokenize(source) if t.kind not in ('comment','space')])
        source=self.source+'\nRCC_AHB1ENR := 0;'
        with self.assertRaisesRegex(ValueError,'FIX001.*outside the verified RCC statements'):
            lower([t for t in tokenize(source) if t.kind not in ('comment','space')])


if __name__=='__main__':
    unittest.main()
