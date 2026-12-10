"""Check the shared project opt-in and its CLI forwarding."""

from contextlib import redirect_stdout
from dataclasses import replace
from io import StringIO
import unittest
from unittest.mock import patch

import apc
from compat.armbuild import board_sources
from compat.startup_fpscr import LEGACY_FPSCR_SET_BITS, MEASURED_LAYOUTS, startup_fpscr_bits
from compat.targets import get_target


TARGET = 'STM32F767ZI'
HARDWARE = 'VFPV3_D16'


class StartupFpscrTests(unittest.TestCase):
    def test_project_startup_selection(self):
        target = replace(get_target(TARGET),fpu=HARDWARE)
        for layout in MEASURED_LAYOUTS:
            with self.subTest(layout=layout):
                default,_ = board_sources(target,fixed_dtcm_record=True,dtcm_layout=layout)
                opted,_ = board_sources(target,fixed_dtcm_record=True,dtcm_layout=layout,legacy_fpscr=True)
                self.assertNotIn('vmsr fpscr',default)
                operation = 'vmrs r1, fpscr\n  orr r1, r1, #0x00c00000\n  vmsr fpscr, r1'
                self.assertIn(operation,opted)
                self.assertGreater(opted.index(operation),opted.index('dsb\n  isb'))
                self.assertEqual(startup_fpscr_bits(TARGET,HARDWARE,layout,legacy_fpscr=True),
                                 LEGACY_FPSCR_SET_BITS)

    def test_h7_legacy_hardware_mode_is_explicit(self):
        for name in ('STM32H743VI', 'STM32H723ZG'):
            self.assertEqual(startup_fpscr_bits(name, HARDWARE, None), 0)
            self.assertEqual(startup_fpscr_bits(name, HARDWARE, None, legacy_fpscr=True),
                             LEGACY_FPSCR_SET_BITS)
            with self.assertRaisesRegex(ValueError, 'FP001'):
                startup_fpscr_bits(name, 'SOFT', None, legacy_fpscr=True)

    def test_requires_hardware_and_measured_layout(self):
        for target,fpu,layout in ((TARGET,HARDWARE,None),(TARGET,HARDWARE,'aero15t'),
                                  (TARGET,'SOFT','goz-shuttle'),('STM32F401RC',HARDWARE,'goz-g2t')):
            with self.subTest(target=target,fpu=fpu,layout=layout):
                self.assertEqual(startup_fpscr_bits(target,fpu,layout),0)
                with self.assertRaisesRegex(ValueError,'FP001.*--legacy-fpscr'):
                    startup_fpscr_bits(target,fpu,layout,legacy_fpscr=True)
        with self.assertRaisesRegex(ValueError,'FP001.*--goz-g2t-legacy-fpscr'):
            startup_fpscr_bits(TARGET,HARDWARE,'goz-shuttle',goz_g2t_legacy_fpscr=True)

    def test_cli_build_and_mparm_forward_the_explicit_option(self):
        project = 'G3D.mppar'
        info = {'vendorOptionsReplaced':[], 'vendorLibrariesReplaced':[], 'translatedFlags':[]}
        for argv in (['build',project,'--dtcm-layout','goz-shuttle','--legacy-fpscr'],
                     ['mparm','--dtcm-layout','goz-shuttle','--legacy-fpscr','--','-N'+project]):
            with (self.subTest(argv=argv), patch.object(apc,'build',return_value={}) as build,
                    patch('compat.mparm.parse_mparm',return_value=(project,[],[],info)),
                    redirect_stdout(StringIO())):
                self.assertEqual(apc.main(argv),0)
                self.assertTrue(build.call_args.kwargs['legacy_fpscr'])
                self.assertEqual(build.call_args.kwargs['dtcm_layout'],'goz-shuttle')
                self.assertFalse(build.call_args.kwargs['goz_g2t_legacy_fpscr'])


if __name__=='__main__':
    unittest.main()
