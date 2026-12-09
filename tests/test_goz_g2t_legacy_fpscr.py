"""Check that legacy GOZ-G2T rounding is a bounded hardware startup option."""

import unittest
from dataclasses import replace

from compat.armbuild import board_sources
from compat.goz_g2t_dtcm import PROFILE, TARGET, validate_legacy_fpscr
from compat.targets import get_target, select_fpu


class G2TLegacyFpscrTests(unittest.TestCase):
    def test_explicit_and_default_startup(self):
        target = get_target(TARGET)
        target = replace(target,fpu=select_fpu(target,'auto',()))
        default,_ = board_sources(target,fixed_dtcm_record=True,dtcm_layout=PROFILE)
        opted,_ = board_sources(target,fixed_dtcm_record=True,dtcm_layout=PROFILE,goz_g2t_legacy_fpscr=True)
        self.assertNotIn('vmsr fpscr',default)
        self.assertIn('orr r1, r1, #0x00c00000\n  vmsr fpscr, r1',opted)

    def test_requires_the_matching_target_layout_and_fpu(self):
        target = get_target(TARGET)
        target = replace(target,fpu=select_fpu(target,'auto',()))
        self.assertRaisesRegex(ValueError,'FP001',validate_legacy_fpscr,TARGET,target.fpu,None)
        self.assertRaisesRegex(ValueError,'FP001',validate_legacy_fpscr,TARGET,'SOFT',PROFILE)
        self.assertRaisesRegex(ValueError,'FP001',validate_legacy_fpscr,'STM32F401RC',target.fpu,PROFILE)
        with self.assertRaisesRegex(ValueError,'FP001'):
            board_sources(replace(target,fpu='SOFT'),fixed_dtcm_record=True,dtcm_layout=PROFILE,
                          goz_g2t_legacy_fpscr=True)


if __name__ == '__main__':
    unittest.main()
