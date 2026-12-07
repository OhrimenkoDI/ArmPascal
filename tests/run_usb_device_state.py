"""Pure owned USB state transitions; actual ARM execution, no USB/MMIO emulation."""
import json,hashlib
from datetime import datetime,timezone
from pathlib import Path
import apc
from compat.targets import TARGETS
from emulator_version import engine_info
from run_record_layout import observe

ROOT=apc.ROOT;WORK=ROOT/'build/usb-device-state-tests'
UNIT=ROOT/'libraries/usb/ArmUSBDeviceState.mpas';MARKER=0x600D008E
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def scenarios():
    rows=[]
    states=[(a,c) for a in (0,1,5,127) for c in (0,1)]+[(128,0),(5,2)]
    for address,configuration in states:
        rows.append((0,address,configuration,0,1))
        for value in (0,1,5,127,128,255,256,65535):rows.append((1,address,configuration,value,1))
        for value in (0,1,2,255,256,257,65535):
            for ready in (0,1):rows.append((2,address,configuration,value,ready))
    # Persistent sequence: address is insufficient for configuration; rejecting
    # a request/class failure preserves state; deconfiguration/reset clears it.
    for _ in range(4):
        rows.extend([(0,65535,0,0,1),(1,65535,0,5,1),(2,65535,0,1,0),
                     (2,65535,0,1,1),(1,65535,0,127,1),(2,65535,0,0,0),
                     (2,65535,0,0,1),(1,65535,0,127,1),(2,65535,0,257,1),
                     (1,65535,0,0,1),(2,65535,0,1,1),(0,65535,0,0,1)])
    return rows

def reference(rows):
    address=configuration=0;values=[]
    def state(a,c):
        if a==0 and c==0:return 'Default'
        if 1<=a<=127 and c==0:return 'Addressed'
        if 1<=a<=127 and c==1:return 'Configured'
        return 'Invalid'
    for operation,initial_address,initial_configuration,value,ready in rows:
        if initial_address!=65535:address,configuration=initial_address,initial_configuration
        before=state(address,configuration);ok=False
        if operation==0:address=configuration=0;ok=True
        elif operation==1 and before in ('Default','Addressed') and value in range(128):address=value;ok=True
        elif operation==2 and before in ('Addressed','Configured') and value in (0,1) and ready:configuration=value;ok=True
        after=state(address,configuration)
        values.extend((int(ok),address,configuration,int(after=='Configured'),int(after!='Invalid')))
    return values

def prepare():
    rows=scenarios();expected=reference(rows);count=len(expected)
    literals=','.join(str(v) for row in rows for v in row)
    source=f'''program USBDeviceStateProbe;
uses ArmUSBDeviceState;
const Inputs:array[{len(rows)*5}]of word=({literals});
var State:TUSBDeviceState;Results:array[0..{count}]of dword;
  I,Base,OutputIndex:word;Ok:boolean;
begin
  USBStateReset(State);OutputIndex:=0;
  for I:=0 to {len(rows)-1} do begin
    Base:=I*5;
    if Inputs[Base+1]<>65535 then begin
      State.DeviceAddress:=byte(Inputs[Base+1]);
      State.Configuration:=byte(Inputs[Base+2]);
    end;
    case Inputs[Base]of
      0:begin USBStateReset(State);Ok:=true;end;
      1:Ok:=USBStateConfirmAddress(State,Inputs[Base+3]);
      2:Ok:=USBStateConfirmConfiguration(State,Inputs[Base+3],Inputs[Base+4]<>0);
    end;
    Results[OutputIndex]:=0;if Ok then Results[OutputIndex]:=1;Inc(OutputIndex);
    Results[OutputIndex]:=State.DeviceAddress;Inc(OutputIndex);
    Results[OutputIndex]:=State.Configuration;Inc(OutputIndex);
    Results[OutputIndex]:=0;if USBStateConfigured(State)then Results[OutputIndex]:=1;Inc(OutputIndex);
    Results[OutputIndex]:=0;if USBStateValid(State)then Results[OutputIndex]:=1;Inc(OutputIndex);
  end;
  Results[{count}]:=${MARKER:X};while true do;
end.
'''
    path=WORK/'input/USBDeviceStateProbe.mpas';path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(source.replace('\n','\r\n').encode('ascii'))
    return path,rows,expected

def main():
    source,rows,expected=prepare()
    tracked=['tests/run_usb_device_state.py','libraries/usb/ArmUSBDeviceState.mpas','apc.py','tests/run_record_layout.py']
    tracked+=sorted(p.relative_to(ROOT).as_posix() for p in (ROOT/'compat').glob('*.py'))
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
        'scope':'Owned protocol-state bookkeeping after caller-confirmed address/configuration/reset events, independent of hardware. Not a complete USB stack, request parser, endpoint implementation, or replacement of the legacy application yet.',
        'sourceHashes':{p:sha(ROOT/p) for p in tracked},'fpcSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
        'emulator':engine_info(),'sourceSha256':sha(source),'inputs':rows,'expected':expected,'targets':{}}
    try:
        for name,target in TARGETS.items():
            report['targets'][name]={}
            for profile in ('debug','release'):
                out=WORK/name/profile;built=apc.build(source,[UNIT],out,profile,target=name)
                actual,stats=observe(out,source.stem,len(expected),MARKER,target)
                assert actual==expected,(name,profile,[(i,a,b) for i,(a,b) in enumerate(zip(actual,expected)) if a!=b][:10])
                report['targets'][name][profile]={'imageSha256':built['sha256'],'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'checkedValues':len(actual),'execution':stats}
            print(name,len(rows),'state transitions agree in Debug/Release; no USB hardware',flush=True)
        report['summary']={'images':12,'transitionsPerImage':len(rows),'checkedValues':len(expected)*12}
        report['status']='passed'
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:(ROOT/'reports/usb-device-state-tests.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
if __name__=='__main__':main()
