"""Synthetic negative controls for the offline compiler evidence matrix."""
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

if __package__:
    from . import check_compiler_matrix as matrix
else:
    import check_compiler_matrix as matrix


class MatrixTests(unittest.TestCase):
    def image(self, expected='a', **changes):
        meta = dict(elf='Probe.elf', status='passed', profile='debug', target='CPU',
                    sha256='a', flashBytes=5)
        meta.update(changes)
        with patch.object(matrix, 'read', return_value=meta), \
             patch.object(matrix, 'digest', side_effect=['marker', 'a', 'elf']), \
             patch.object(Path, 'stat', return_value=SimpleNamespace(st_size=5)):
            return matrix.check_image(matrix.ROOT/'build/compiler-matrix', 'CPU', 'debug', expected)[0]

    def test_external_mismatch_is_separate(self):
        row = self.image('b')
        self.assertTrue(row['verified'])
        self.assertFalse(row['externalMatch'])
        self.assertIsNone(self.image(None)['externalMatch'])

    def test_marker_mismatch(self):
        for changes in (dict(sha256='b'), dict(status='failed'), dict(profile='release'),
                        dict(target='OTHER'), dict(flashBytes=6)):
            with self.subTest(changes=changes):
                self.assertFalse(self.image(**changes)['verified'])

    def project(self, **changes):
        config = dict(files=['Main.mpas', 'Unit.mpas'], project='Main.mppar', clockHz=7, target='CPU')
        legacy = dict(path='dir/Main.mppar', device='CPU', clockHz=7, sha256='abc',
                      sources=['Main.mpas'], excludedUnits=['Unit.mpas'])
        legacy.update(changes)
        row = {'verified': True}
        matrix.bind_project(row, {'legacyProject': legacy}, config, 'abc')
        return row

    def test_declared_exclusion_is_not_cli_proof(self):
        self.assertTrue(self.project()['manifestBound'])
        self.assertFalse(self.project()['mparmRecorded'])

    def test_unexplained_omission_or_wrong_manifest(self):
        for changes in (dict(excludedUnits=[]), dict(sha256='def'), dict(sources=['Other.mpas']),
                        dict(path='Other.mppar'), dict(clockHz=8)):
            with self.subTest(changes=changes):
                self.assertFalse(self.project(**changes)['manifestBound'])


if __name__ == '__main__':
    unittest.main()
