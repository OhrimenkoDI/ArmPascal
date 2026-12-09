"""Exercise the full-image rollback path without accessing a connected board."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import run_f767_legacy_project_bench as bench


BASELINE={'IPAddress':'10.17.3.10','InterfaceIndex':8}
CANDIDATE={**BASELINE,'IPAddress':'192.168.99.10'}


class F767LegacyBenchTests(unittest.TestCase):
    def run_mocked(self, network_status, *, fail_write=False, keep=False):
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)
            saved=folder/'live-before-1.bin'
            backup=b'original flash'
            saved.write_bytes(backup)
            candidate=b'candidate flash'
            writes=[]

            def program(label,path,data):
                self.assertEqual(path.read_bytes(),data)
                writes.append((label,data))
                if label=='program-candidate' and fail_write:
                    raise RuntimeError('simulated OpenOCD write error')
                return [{'bytes':len(data)},{'bytes':len(data)}]

            def network(_folder,label,_probe,_interface,**_kwargs):
                return {'status':network_status if label=='candidate' else 'passed'}

            with (patch.object(bench,'Programmer') as cls,
                  patch.object(bench,'find_interface',return_value=BASELINE),
                  patch.object(bench,'live_backup',return_value=(saved,backup)),
                  patch.object(bench,'legacy_interface',return_value=(CANDIDATE,True)),
                  patch.object(bench,'host_settings',return_value=[{**CANDIDATE,'AddressState':'Preferred'}]),
                  patch.object(bench,'network',side_effect=network),
                  patch.object(bench,'remove_alias') as remove,
                  patch.object(bench.time,'sleep')):
                cls.return_value.program.side_effect=program
                cls.return_value.identify.return_value={'rawId':0x451,'flashKiB':2048}
                cls.return_value.diagnostics.return_value={'cfsr':0,'hfsr':0}
                cls.return_value.reset.return_value='reset complete'
                passed=bench.run(folder,bench.DEFAULT_SERIAL,candidate,{},keep=keep)
                remove.assert_called_once_with(folder,8)
            stayed=keep and network_status=='passed' and not fail_write
            expected=[('program-candidate',candidate)]
            if not stayed:
                expected.append(('restore-live',backup))
            self.assertEqual(writes,expected)
            record=json.loads((folder/'result.json').read_bytes())
            self.assertEqual(record['restoreStatus'],'kept' if stayed else 'passed')
            self.assertEqual(record['cleanup'],'passed')
            self.assertEqual(record['rollback']['sha256'],bench.sha(backup))
            return passed,record

    def test_candidate_passes_and_original_is_restored(self):
        passed,report=self.run_mocked('passed')
        self.assertTrue(passed)
        self.assertEqual(report['candidateStatus'],'passed')

    def test_failed_network_still_restores_original(self):
        passed,report=self.run_mocked('failed')
        self.assertFalse(passed)
        self.assertEqual(report['candidateStatus'],'failed')
        self.assertIn('three ICMP replies',report['error'])

    def test_failed_write_still_restores_original(self):
        passed,report=self.run_mocked('passed',fail_write=True)
        self.assertFalse(passed)
        self.assertIn('OpenOCD write error',report['error'])

    def test_keeps_only_a_verified_candidate(self):
        for status in ('passed','failed'):
            with self.subTest(status=status):
                passed,_=self.run_mocked(status,keep=True)
                self.assertEqual(passed,status=='passed')

    def test_refuses_legacy_subnet_on_unrelated_interface(self):
        competing={'IPAddress':'192.168.99.12','PrefixLength':24,'InterfaceIndex':4,'AddressState':'Preferred'}
        with patch.object(bench,'host_settings',return_value=[competing]), self.assertRaisesRegex(RuntimeError,'Conflicting'):
            bench.legacy_interface(Path('unused'),BASELINE)


if __name__=='__main__':
    unittest.main()
