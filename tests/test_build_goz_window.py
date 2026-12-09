"""Check that optional GOZ-Window optimizations leave existing build profiles selectable."""

import sys
import unittest
from unittest.mock import patch

import build_goz_window as project


class BuildGozWindowTests(unittest.TestCase):
    def test_existing_default(self):
        with patch.object(sys, 'argv', ['build_goz_window.py']), patch.object(project, 'build') as build:
            project.main()
        build.assert_called_once_with(project.apc.ROOT/'build/goz-window-arm/release', 'release',
                                      compact=False, optimize_size=False, features=[])

    def test_feature_cli_keeps_a_separate_output_directory(self):
        argv = ['build_goz_window.py', '--compact', '--optimize-size',
                '--feature', 'envelope-crc', '--feature', 'tcp-control']
        with patch.object(sys, 'argv', argv), patch.object(project, 'build') as build:
            project.main()
        folder = project.apc.ROOT/'build/goz-window-arm-compact-size-tcp-control-envelope-crc/release'
        build.assert_called_once_with(folder, 'release', compact=True, optimize_size=True,
                                      features=['envelope-crc', 'tcp-control'])

    def test_all_features_use_a_new_directory(self):
        argv = ['build_goz_window.py', '--compact', '--optimize-size', '--feature', 'tcp-control',
                '--feature', 'envelope-crc', '--feature', 'input-crc', '--feature', 'internet-checksum']
        with patch.object(sys, 'argv', argv), patch.object(project, 'build') as build:
            project.main()
        base = project.apc.ROOT/'build/goz-window-arm-compact-size-tcp-control-envelope-crc-input-crc-internet-checksum/release'
        build.assert_called_once_with(base, 'release', compact=True, optimize_size=True,
                                      features=['tcp-control', 'envelope-crc', 'input-crc', 'internet-checksum'])

    def test_forward_selected_fixes_once_to_the_compiler(self):
        result = {'target': 'STM32F767ZI', 'legacyProject': {'sources': list(range(25)), 'excludedUnits': []},
                  'preprocessing': {'flags': ['w7']}}
        with patch.object(project, 'verify_snapshot'), patch.object(project.apc, 'build', return_value=result) as build:
            project.build(project.apc.ROOT/'build/option-test', 'release',
                          features=('internet-checksum', 'input-crc', 'envelope-crc', 'tcp-control', 'tcp-control'))
        self.assertEqual(build.call_args.kwargs['fixes'],
                         (*project.FIXES, project.TCP_CONTROL_FIX, project.ENVELOPE_CRC_FIX,
                          'goz-window-input-crc-inline', project.CHECKSUM_FIX))
        self.assertEqual(build.call_args.kwargs['libraries'], project.LIBRARIES)

    def test_reject_unknown_feature_from_python(self):
        with self.assertRaisesRegex(ValueError, 'Unknown GOZ-Window build features'):
            project.build(project.apc.ROOT/'build/option-test', 'release', features=('unknown',))
