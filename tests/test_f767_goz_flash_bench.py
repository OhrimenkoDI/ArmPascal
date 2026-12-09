"""Exercise the GOZ-Window operator flow without a probe or network."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import run_goz_f767_flash_bench as bench


INTERFACE = {'IPAddress':'10.17.3.10','PrefixLength':24,'InterfaceIndex':13,'InterfaceAlias':'Bench'}
PEER = {'IPAddress':'10.17.3.15','LinkLayerAddress':'0E-AD-0A-11-03-0F','State':5}
PING = {'replyIPv4':'10.17.3.15','icmpStatus':0}


class F767NetworkTests(unittest.TestCase):
    def test_scoped_cache_clear_and_ping_source(self):
        ping = Mock(return_value=PING)
        folder = Path('.')
        with patch.object(bench,'neighbors',side_effect=[[PEER],[],[PEER]]), \
             patch.object(bench,'invoke',return_value=(0,'')) as invoke, \
             patch.object(bench.time,'sleep'):
            reported = bench.observe_network(folder,'test',INTERFACE,ping,3)
        self.assertEqual(reported['status'],'passed')
        self.assertEqual(reported['matchingIcmpReplies'],3)
        invoke.assert_called_once_with(folder,'test-arp-delete',
                                       ['arp.exe','-d','10.17.3.15','10.17.3.10'],check=False)
        self.assertEqual([call.args for call in ping.call_args_list],[('10.17.3.10',)]*3)

    def test_retained_cache_never_passes_or_sends_a_ping(self):
        ping = Mock(return_value=PING)
        with patch.object(bench,'neighbors',side_effect=[[PEER],[PEER]]), \
             patch.object(bench,'invoke',return_value=(1,'')):
            reported = bench.observe_network(Path('.'),'test',INTERFACE,ping,3)
        self.assertEqual(reported['status'],'failed')
        ping.assert_not_called()

    def test_unresolved_zero_mac_allows_fresh_resolution(self):
        missing = {**PEER,'LinkLayerAddress':'00-00-00-00-00-00','State':0}
        ping = Mock(return_value=PING)
        with patch.object(bench,'neighbors',side_effect=[[missing],[missing],[PEER]]), \
             patch.object(bench,'invoke',return_value=(0,'')),patch.object(bench.time,'sleep'):
            reported = bench.observe_network(Path('.'),'test',INTERFACE,ping,3)
        self.assertEqual(reported['status'],'passed')
        self.assertTrue(reported['arpUnresolvedBeforePing'])
        self.assertFalse(reported['arpRecreatedObserved'])

    def test_auto_repopulated_neighbor_requires_live_hardware_mac(self):
        ping = Mock(return_value=PING)
        hardware = Mock(return_value='0e-ad-0a-11-03-0f')
        with patch.object(bench,'neighbors',side_effect=[[PEER],[PEER],[PEER]]), \
             patch.object(bench,'invoke',return_value=(0,'')), patch.object(bench.time,'sleep'):
            reported = bench.observe_network(Path('.'),'test',INTERFACE,ping,3,hardware)
        hardware.assert_called_once_with('test-hardware-mac')
        self.assertEqual(reported['status'],'passed')
        self.assertFalse(reported['arpRecreatedObserved'])
        self.assertEqual(ping.call_count,3)

    def test_auto_repopulated_neighbor_refuses_different_hardware_mac(self):
        ping = Mock(return_value=PING)
        with patch.object(bench,'neighbors',side_effect=[[PEER],[PEER]]), \
             patch.object(bench,'invoke',return_value=(0,'')):
            reported = bench.observe_network(Path('.'),'test',INTERFACE,ping,3,lambda _: '00-00-00-00-00-01')
        self.assertEqual(reported['status'],'failed')
        ping.assert_not_called()

    def test_valid_reply_from_another_mac_never_passes(self):
        peer = {**PEER,'LinkLayerAddress':'00-00-00-00-00-11'}
        with patch.object(bench,'neighbors',side_effect=[[],[],[peer]]), patch.object(bench.time,'sleep'):
            reported = bench.observe_network(Path('.'),'test',INTERFACE,Mock(return_value=PING),3)
        self.assertEqual(reported['status'],'failed')
        self.assertEqual(reported['matchingIcmpReplies'],3)

    def test_physical_network_address_selection_uses_subnet(self):
        other = {'IPAddress':'192.168.69.6','PrefixLength':24,'InterfaceIndex':10}
        with patch.object(bench,'powershell_json',return_value=[other,INTERFACE]):
            self.assertEqual(bench.find_interface(Path('.'),None),INTERFACE)
            with self.assertRaisesRegex(RuntimeError,'Expected exactly one'):
                bench.find_interface(Path('.'),10)


class F767OperatorTests(unittest.TestCase):
    def run_mock(self, *, candidate_network='passed', baseline_network='passed', keep=False,
                 hold=False, restore=False, fail_program=False):
        network_states = [candidate_network] if restore else [baseline_network,candidate_network,'passed']
        with tempfile.TemporaryDirectory() as work, patch.object(bench,'IPv4Ping'), \
             patch.object(bench,'Programmer') as factory, patch.object(bench,'find_interface',return_value=INTERFACE), \
             patch.object(bench,'observe_network',side_effect=[{'status':status} for status in network_states]), \
             patch.object(bench,'record_report'),patch.object(bench.time,'sleep'):
            cube = factory.return_value
            if fail_program:
                cube.program.side_effect = [RuntimeError('program interrupted'),[{}]]
            report = {}
            failed = candidate_network=='failed' or baseline_network=='failed' or fail_program
            options = dict(interface_index=None,keep_failed=keep,hold=hold,restore_only=restore,settling=0)
            args = (Path(work),bench.DEFAULT_SERIAL,b'new image',b'archived image',report)
            if failed:
                with self.assertRaises(RuntimeError):
                    bench.run(*args,**options)
            else:
                bench.run(*args,**options)
            return cube,report

    def test_successful_run_verifies_before_reset(self):
        cube,report = self.run_mock()
        self.assertEqual([call[0] for call in cube.method_calls],['identify','read_pair','program','reset'])
        self.assertEqual(report['status'],'passed')

    def test_bad_baseline_blocks_flash(self):
        cube,report = self.run_mock(baseline_network='failed')
        cube.program.assert_not_called()
        cube.diagnostics.assert_not_called()
        self.assertEqual(report['status'],'failed')

    def test_candidate_bad_ping_restores_verified_backup(self):
        cube,report = self.run_mock(candidate_network='failed')
        self.assertEqual([call.args[0] for call in cube.program.call_args_list],
                         ['program-candidate','restore-after-failure'])
        self.assertIn('restoreReadback',report)
        self.assertEqual(report['restoredNetwork']['status'],'passed')

    def test_failed_program_can_recover_from_partial_write(self):
        cube,report = self.run_mock(fail_program=True)
        self.assertEqual(cube.program.call_count,2)
        self.assertEqual(cube.reset.call_count,1)
        self.assertEqual(report['status'],'failed')

    def test_keep_failed_leaves_candidate_and_halts_when_requested(self):
        cube,report = self.run_mock(candidate_network='failed',keep=True,hold=True)
        cube.diagnostics.assert_called_once_with(True)
        cube.program.assert_called_once()
        self.assertNotIn('restoreReadback',report)

    def test_restore_only_skips_network_baseline(self):
        cube,report = self.run_mock(restore=True)
        cube.read_pair.assert_not_called()
        self.assertEqual(cube.program.call_args.args[0],'restore-archive')
        self.assertEqual(report['status'],'restored')


class F767OpenOcdTests(unittest.TestCase):
    def test_selects_f767_checks_raw_id_then_writes_verifies_and_reads(self):
        data = b'abcdefg'
        with tempfile.TemporaryDirectory() as work, patch.object(bench.apc,'backend') as backend, \
             patch.object(bench,'invoke',return_value=(0,'shutdown command invoked')) as invoke:
            backend.return_value.tools.return_value = {'openocd':'openocd','openocdScripts':'scripts'}
            folder = Path(work)
            image = folder/'candidate.bin'
            image.write_bytes(data)
            programmer = bench.Programmer(folder,bench.DEFAULT_SERIAL)
            with patch.object(programmer,'identify') as identify, patch.object(programmer,'read_pair') as read:
                programmer.program('candidate',image,data)
            identify.assert_called_once_with('candidate-identity')
            read.assert_called_once_with('candidate-readback',data,halt=True)
            config = (folder/'candidate.cfg').read_text(encoding='ascii')
            self.assertIn(f'adapter serial {bench.DEFAULT_SERIAL}',config)
            self.assertIn('source [find target/stm32f7x.cfg]',config)
            self.assertIn('cortex_m reset_config sysresetreq',config)
            self.assertLess(config.index('[mrh 0x1ff0f442] != 2048'),config.index('reset halt'))
            self.assertLess(config.index('flash write_image erase'),config.index('verify_image'))
            self.assertEqual(invoke.call_args.args[2][:3],['openocd','-s','scripts'])

    def test_failed_openocd_verification_stops_before_readback(self):
        with tempfile.TemporaryDirectory() as work:
            image = Path(work)/'candidate.bin'
            image.write_bytes(b'abcdefg')
            programmer = bench.Programmer(Path(work),bench.DEFAULT_SERIAL)
            with patch.object(programmer,'identify'), \
                 patch.object(programmer,'openocd',side_effect=RuntimeError('verification failed')), \
                 patch.object(programmer,'read_pair') as read, self.assertRaisesRegex(RuntimeError,'verification failed'):
                programmer.program('candidate',image,b'abcdefg')
            read.assert_not_called()


if __name__=='__main__':
    unittest.main()
