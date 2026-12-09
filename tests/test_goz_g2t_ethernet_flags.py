"""Guard the pinned G2T Ethernet driver and its two fixed flag stores."""

from pathlib import Path
import unittest

from compat.eth_mmio_f767 import G2T_DRIVER, G2T_FIX, TARGET, verify_project
from compat.fixes import prepare_fixed_sources
from compat.frontend import CompatibilityError, translate
from compat.project import read_source
from compat.string_project import StringProject


ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-G2T'
PERF = '''unit uPerf;
var MainStatus:DWord; absolute 0x2000F000;
sCamFrontMAKisOk:sbit at MainStatus.16;
sCamBackMAKisOk:sbit at MainStatus.18;
implementation end.
'''
DRIVER = '''unit Drv_Ethernet;
uses uPerf;
type TMAC_Addr=array[0..5] of Byte;
  TARP=record
    SenderMacAddress:TMAC_Addr;
    SenderIPAddress:DWord;
  end;
  TEth_Pkts=record wARP:TARP; end;
  TConnect=record
    Prefix:array[0..17] of Byte;
    RemoteMAK:TMAC_Addr;
    Reserved:array[24..41] of Byte;
    Time0:Word;
  end;
const cCamFrontIP=11; cCamBackIP=22;
var Eth_Connect_CamFront,Eth_Connect_CamBack,Eth_Connect_Dsp:TConnect;
procedure ARP_Process(var Pkts:TEth_Pkts);
implementation
procedure Ether_Send; label Jump_Err;
begin
  goto Jump_Err;
  Jump_Err:
  Eth_Connect_Dsp.Time0 := 0;
end;
procedure Ether_Init;
begin with Eth_Connect_Dsp do begin Time0:=0; end; end;
function IsSame_IP(first,second:DWord):Boolean;
begin Result:=first=second; end;
procedure ARP_Process(var Pkts:TEth_Pkts);
begin
  If IsSame_IP(Pkts.wARP.SenderIPAddress,cCamFrontIP) then begin
    Eth_Connect_CamFront.RemoteMAK := Pkts.wARP.SenderMACAddress;
    sCamFrontMAKisOk := 1;
    Eth_Connect_CamFront.Time0:=10;
  end;
  If IsSame_IP(Pkts.wARP.SenderIPAddress,cCamBackIP) then begin
    Eth_Connect_CamBack.RemoteMAK := Pkts.wARP.SenderMACAddress;
    sCamBackMAKisOk := 1;
    Eth_Connect_CamBack.Time0:=10;
  end;
end;
end.
'''


def convert(source=DRIVER,perf=PERF,*,role=G2T_DRIVER):
    paths = ['Drv_Ethernet.mpas','uPerf.mpas']
    project = StringProject([source,perf],paths)
    return translate(source,paths[0],target=TARGET,project_string_storage=project,ethernet_mmio_role=role)


class G2TEthernetTests(unittest.TestCase):
    def test_exact_pinned_driver_and_shared_hal(self):
        names = ('HAL_Ethernet.mpas','HAL_STM32F7xx.mpas','Drv_Ethernet.mpas')
        paths = [SNAPSHOT/'Ethernet'/name for name in names]
        if not all(path.is_file() for path in paths):
            self.skipTest('GOZ-G2T snapshot is not installed')
        texts = [read_source(path)[0] for path in paths]
        prepared,remaining,applied = prepare_fixed_sources(paths,texts,(G2T_FIX,'ether-address-copies'))
        self.assertFalse(remaining)
        self.assertEqual(verify_project(paths,prepared,applied,TARGET),
                         {str(paths[0]):'registers',str(paths[2]):G2T_DRIVER})
        wrong_driver = SNAPSHOT.with_name('GOZ-Shuttle')/'Ethernet'/names[-1]
        with self.assertRaisesRegex(ValueError,'FIX001.*goz-g2t-ether-mmio'):
            prepare_fixed_sources([*paths[:2],wrong_driver],[*texts[:2],read_source(wrong_driver)[0]],(G2T_FIX,))

    def test_only_the_two_bare_verified_g2t_assignments_are_lowered(self):
        code,metadata = convert()
        self.assertTrue(metadata['requiresRAMBits'])
        for bit in (16,18):
            self.assertIn(f'APCWriteRAMBit($2000F000, 32, {bit}, $1)',code)
        with self.assertRaisesRegex(CompatibilityError,'MP022.*label'):
            convert(role='driver')
        for variant in (DRIVER.replace('sCamBackMAKisOk := 1','sCamBackMAKisOk := 0'),
                        DRIVER.replace('Jump_Err','Another_Label'),
                        DRIVER.replace('with Eth_Connect_Dsp','with Eth_Connect_CamBack'),
                        DRIVER.replace('Eth_Connect_CamBack.Time0:=10','Eth_Connect_CamBack.Time0:=11')):
            with self.subTest(variant=variant), self.assertRaisesRegex(CompatibilityError,'MP022.*G2T'):
                convert(variant)
        with self.assertRaisesRegex(CompatibilityError,'MP022.*G2T'):
            convert(perf=PERF.replace('MainStatus.16','MainStatus.15'))


if __name__=='__main__':
    unittest.main()
