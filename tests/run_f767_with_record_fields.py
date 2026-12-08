"""Verify the plain record initialization form used in GOZ-Window Ether_Init."""
import json

import apc
import compare_targets as native
from compat.targets import TARGETS
from run_record_layout import observe
from run_record_strings import native_values


ROOT = native.ROOT
WORK = ROOT / 'build/f767-with-record-fields'
MARKER = 0x600D0073
EXPECTED = [7, 9, 500, 0, 0x1234, 0, 2111, 0, 49001, 4001,
            10, 0, 12, 0, 15, 15, 6, 73, 80]
PROBE = """program RecordWithProbe;
type TMac=array[0..5] of byte;
     TIp=array[0..3] of byte;
     TConnect=record
       StatusWord:word;
       PeerID,Sequence:dword;
       RemoteMac:TMac; RemoteIP:TIp; RemotePort:word;
       LocalIP:TIp; LocalPort:word; Timeout:word;
     end;
     TText=record Head:string[4]; end;
const ReadyValue:word=9;
      PeerMac:TMac=(0,2,4,6,8,12); ZeroMac:TMac=(0,0,0,0,0,0);
      PeerIP:TIp=(10,0,0,10); ZeroIP:TIp=(0,0,0,0);
      HostIP:TIp=(10,17,3,15);
      PeerPort=2111; ClientPort=49001; ServerPort=4001;
var ConnectionA,Unrelated:TText;
    ClientLink:TConnect; ServerLink:TConnect;
    StatusWord:word;
    Results:array[0..19] of dword;
begin
  StatusWord:=7;
  ConnectionA.Head:='IP';
  with ClientLink do begin
    StatusWord:=ReadyValue; PeerID:=0; Sequence:=0x1234; Timeout:=10*50;
    RemoteMac:=PeerMac; RemoteIP:=PeerIP; RemotePort:=PeerPort;
    LocalIP:=HostIP; LocalPort:=ClientPort;
  end;
  with ServerLink do begin
    StatusWord:=ReadyValue; PeerID:=0; Sequence:=0; Timeout:=0;
    RemoteMac:=ZeroMac; RemoteIP:=ZeroIP; RemotePort:=0;
    LocalIP:=HostIP; LocalPort:=ServerPort;
  end;
  Unrelated.Head:=ConnectionA.Head;
  Results[0]:=StatusWord; Results[1]:=ClientLink.StatusWord;
  Results[2]:=ClientLink.Timeout; Results[3]:=ServerLink.Timeout;
  Results[4]:=ClientLink.Sequence; Results[5]:=ServerLink.Sequence;
  Results[6]:=ClientLink.RemotePort; Results[7]:=ServerLink.RemotePort;
  Results[8]:=ClientLink.LocalPort; Results[9]:=ServerLink.LocalPort;
  Results[10]:=ClientLink.RemoteIP[3]; Results[11]:=ServerLink.RemoteIP[3];
  Results[12]:=ClientLink.RemoteMac[5]; Results[13]:=ServerLink.RemoteMac[5];
  Results[14]:=ClientLink.LocalIP[3]; Results[15]:=ServerLink.LocalIP[3];
  Results[16]:=SizeOf(ClientLink.RemoteMac);
  Results[17]:=Byte(Unrelated.Head[0]); Results[18]:=Byte(Unrelated.Head[1]);
  Results[19]:=$600D0073;
  while true do;
end.
"""


def main():
    source = WORK / 'inputs/RecordWithProbe.mpas'
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(PROBE.replace('\n', '\r\n').encode('ascii'))
    target = TARGETS['STM32F767ZI']
    native.WORK = WORK / 'native'
    compiler = native.prepare_native(target)
    out, built = native.build_native(compiler, target, source, (), libraries=['__Lib_String.emcl'])
    values = native_values(out, built, target, compiler, source.stem, len(EXPECTED), MARKER)
    assert values == EXPECTED, ('mPARM', values, EXPECTED)
    result = {'target': target.name, 'hardwareTested': False,
              'mPARM': {'values': values, 'binSha256': built['sha256']}, 'profiles': {}}
    for profile in ('debug', 'release'):
        out = WORK / profile
        built = apc.build(source, [], out, profile, target=target.name)
        values, stats = observe(out, source.stem, len(EXPECTED), MARKER, target)
        assert values == EXPECTED, (profile, values, EXPECTED)
        result['profiles'][profile] = {'values': values, 'execution': stats,
                                       'binSha256': built['sha256']}
    (ROOT / 'reports/f767-with-record-fields-tests.json').write_text(
        json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(target.name, len(EXPECTED), 'values match mPARM and ARM Debug/Release')


if __name__ == '__main__':
    main()
