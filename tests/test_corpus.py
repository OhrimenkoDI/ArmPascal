import tempfile
from pathlib import Path
import unittest
from compat.corpus import snapshot_project, verify_snapshot, analyse_project


class CorpusTests(unittest.TestCase):
    def test_missing_defines_never_selects_a_default_branch_silently(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            (root/'P.mppar').write_bytes(b'[DEVICE]\nName=STM32F401CC\nClock=16000000\n[FILES]\nFile0=P.mpas\n[PLDS]\nFile0=missing.pld\n')
            (root/'P.mpas').write_bytes(b'program P; begin end.')
            result=analyse_project(root/'P.mppar',root)
            self.assertEqual(result['frontendAccepted'],0)
            self.assertEqual(result['firstDiagnosticCounts'],{'PP002':1})
            self.assertTrue(result['definesErrors'])

    def test_snapshot_is_byte_identical_and_reused_without_original_changes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); original = root/'old'; original.mkdir()
            data = b'unit Old;\r\n{\xcf\xf0\xe8\xe2\xe5\xf2}\r\n'
            (original/'Old.mpas').write_bytes(data)
            (original/'old.emcl').write_bytes(b'private library')
            (original/'.git').mkdir(); (original/'.git/ignored.mpas').write_bytes(b'ignore')
            snapshot = root/'copy'
            result = snapshot_project(original,snapshot)
            self.assertEqual(len(result['files']),2)
            self.assertEqual((snapshot/'Old.mpas').read_bytes(),data)
            self.assertEqual((original/'Old.mpas').read_bytes(),data)
            (original/'Old.mpas').write_bytes(b'changed later')
            snapshot_project(original,snapshot)
            self.assertEqual((snapshot/'Old.mpas').read_bytes(),data)
            (snapshot/'Old.mpas').write_bytes(b'corrupted')
            with self.assertRaisesRegex(ValueError,'integrity'):
                verify_snapshot(snapshot)

    def test_snapshot_must_not_overlap_original(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for path in [root, root/'copy', root.parent]:
                with self.subTest(path=path),self.assertRaisesRegex(ValueError,'separate trees'):
                    snapshot_project(root,path)

    def test_matrix_records_missing_external_and_unsupported_sources(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); old=root/'old';old.mkdir()
            (old/'P.mppar').write_bytes(b'[DEVICE]\nName=STM32F401CC\nClock=84000000\n[FILES]\nFile0=P.mpas\nFile1=missing.mpas\nFile2=../outside.mpas\n[SEARCH_PATH]\nPath0=../external\n[BINARIES]\nFile0=lib.emcl\n')
            (old/'P.mpas').write_bytes(b'program P; begin end.')
            (old/'U.mpas').write_bytes(b'unit U; var X:dword absolute 0x40000000; implementation end.')
            (old/'BadEncoding.mpas').write_bytes(b'unit B; {\x98} implementation end.')
            snapshot=root/'copy';snapshot_project(old,snapshot)
            result=analyse_project(snapshot/'P.mppar',snapshot)
            self.assertEqual(result['target'],'STM32F401CC')
            self.assertEqual(result['frontendAccepted'],1)
            self.assertEqual(result['missingInputs'],['missing.mpas','lib.emcl'])
            self.assertEqual(result['externalInputs'],['../outside.mpas'])
            self.assertEqual(result['externalSearchPaths'],['../external'])
            self.assertEqual(result['firstDiagnosticCounts'],{'MP006':1,'ENC001':1})


if __name__=='__main__':unittest.main()
