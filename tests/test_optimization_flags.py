"""Pin the supported size recipes and CLI forwarding without an ARM toolchain."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import unittest
from unittest.mock import patch

import apc
from compat.armbuild import optimization_flags


class OptimizationFlagsTests(unittest.TestCase):
    def test_selects_target_specific_release_flags(self):
        self.assertEqual(optimization_flags('STM32F401RC', 'release', True), ('-O3', '-Os'))
        self.assertEqual(optimization_flags('STM32F767ZI', 'release', True), ('-O2', '-Os'))
        self.assertEqual(optimization_flags('STM32F401RC', 'release'), ('-O2',))
        self.assertEqual(optimization_flags('STM32F767ZI', 'debug'), ('-O-',))

    def test_rejects_unverified_targets_and_debug(self):
        with self.assertRaisesRegex(ValueError, 'OPT001.*STM32F401CC'):
            optimization_flags('STM32F401CC', 'release', True)
        with self.assertRaisesRegex(ValueError, 'OPT001.*--profile release'):
            optimization_flags('STM32F401RC', 'debug', True)

    def test_build_cli_forwards_opt_in(self):
        for options in ([], ['--optimize-size']):
            with (
                self.subTest(options=options),
                patch.object(apc, 'build', return_value={}) as build,
                redirect_stdout(io.StringIO()),
            ):
                result = apc.main(['build', 'Demo.mpas', '--profile', 'release', *options])
                self.assertEqual(result, 0)
                self.assertEqual(build.call_args.kwargs['optimize_size'], bool(options))

    def test_mparm_cli_forwards_opt_in_before_legacy_arguments(self):
        info = {'vendorOptionsReplaced': [], 'vendorLibrariesReplaced': [], 'translatedFlags': ['-DBG']}
        project = Path('Demo.mppar')
        with (
            patch('compat.mparm.parse_mparm', return_value=(project, [], [], info)) as parse,
            patch.object(apc, 'build', return_value={}) as build,
            redirect_stdout(io.StringIO()),
        ):
            result = apc.main(['mparm', '--profile', 'release', '--optimize-size', '--', '-NDemo.mppar', '-DBG'])
        self.assertEqual(result, 0)
        self.assertEqual(parse.call_args.args[0], ['-NDemo.mppar', '-DBG'])
        self.assertEqual(build.call_args.args[3], 'release')
        self.assertTrue(build.call_args.kwargs['optimize_size'])


if __name__ == '__main__':
    unittest.main()
