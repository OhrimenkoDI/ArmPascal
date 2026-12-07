"""Byte-decoding and bounded standard USB request plans on actual ARM code."""
import json,struct,hashlib
from datetime import datetime,timezone
from unittest.mock import patch
import apc
import run_record_layout as layout
from compat.targets import TARGETS
from emulator_version import engine_info
from unicorn import UC_HOOK_MEM_READ

ROOT=apc.ROOT;WORK=ROOT/'build/usb-setup-tests';MARKER=0x600D0091;BATCH=64
UNITS=[ROOT/'libraries/usb/ArmUSBDeviceState.mpas',ROOT/'libraries/usb/ArmUSBSetup.mpas']
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
digest=lambda x:hashlib.sha256(json.dumps(x,separators=(',',':')).encode()).hexdigest()

def scenarios():
    result=[];seen=set()
    def add(packet,state=(5,0),status=0,count=8,null=0):
        row=(*state,status,count,null,*packet)
        if row not in seen:seen.add(row);result.append(row)
    def raw(rt,r,v=0,i=0,n=0):return tuple(struct.pack('<BBHHH',rt,r,v,i,n))
    bases=[raw(0x80,0,n=2),raw(0,5,7),raw(0x80,6,0x100,n=18),raw(0x80,8,n=1),raw(0,9,1)]
    # First batch deliberately includes useful positive/negative hardware cases.
    for state in ((0,0),(5,0),(5,1)):
        for packet in bases:add(packet,state)
    for packet in [raw(0,5,0),raw(0,5,127),raw(0,5,128),raw(0,9,0),raw(0,9,257),
                   raw(0x80,6,0x200,n=9),raw(0x80,6,0x300),raw(0x80,6,0x301,0x409,255),
                   raw(0x80,6,0x101,n=18),raw(0x80,6,0x600,n=18),raw(0x81,8,n=1),raw(0xC0,8,n=1)]:add(packet)
    for packet in bases:
        for count,null in ((0,0),(7,0),(9,0),(65535,0),(8,1)):add(packet,count=count,null=null)
    for status in (0,1,2,3,4,0x100,65535):add(bases[0],status=status)
    for packet in bases:
        for state in ((0,1),(128,0),(5,2)):add(packet,state)
    for packet in bases:
        for rt in range(256):add((rt,*packet[1:]))
    for request in range(256):
        for rt in (0,0x80):add(raw(rt,request))
    for packet in bases:
        fields=list(struct.unpack('<BBHHH',bytes(packet)))
        for field in (2,3,4):
            for value in (0,1,2,127,128,255,256,257,32767,32768,65535):
                changed=fields.copy();changed[field]=value;add(raw(*changed))
        for byte_index in range(8):
            for value in (0,1,127,128,255):
                changed=list(packet);changed[byte_index]=value;add(changed)
    return result

def reference(row):
    address,configuration,status,count,null,*raw=row
    decoded=count==8 and not null
    if not decoded:return [0,0,165,90,0x1234,0x5678,0x9ABC,0x55,0x1357,0x2468,0xABCD,address,configuration,0xC3,0x3C]
    rt,request,value,index,length=struct.unpack('<BBHHH',bytes(raw))
    kind=response_length=response_value=language=0
    state_valid=address<=127 and configuration in (0,1) and (address!=0 or configuration==0)
    # Declarative constraints independent of the target's byte parser and CASE.
    fixed={0:(0x80,0,0,2),8:(0x80,0,0,1)}
    if state_valid and request in fixed and (rt,value,index,length)==fixed[request] and address:
        if request==8:kind,response_length,response_value=1,1,configuration
        elif status in (0,1,2,3):kind,response_length,response_value=1,2,status
    if state_valid and request==5 and rt==0 and index==length==0 and configuration==0 and value<128:
        kind,response_value=2,value
    if state_valid and request==9 and rt==0 and index==length==0 and address and value in (0,1):
        kind,response_value=3,value
    if state_valid and request==6 and rt==0x80:
        descriptor_type,descriptor_index=divmod(value,256)
        if descriptor_type==3 or descriptor_type in (1,2) and descriptor_index==0 and index==0:
            kind,response_length,response_value,language=4,length,value,index
    return [1,int(kind!=0),rt,request,value,index,length,kind,response_length,response_value,language,address,configuration,0xC3,0x3C]

def batches():
    cases=scenarios();return [cases[i:i+BATCH] for i in range(0,len(cases),BATCH)]

def prepare(index,rows):
    count=len(rows)*15;expected=[v for row in rows for v in reference(row)]
    literals=','.join(str(v) for row in rows for v in row)
    name=f'USBSetupProbe{index:03d}'
    source=f'''program {name};
uses ArmUSBDeviceState,ArmUSBSetup;
const Inputs:array[{len(rows)*13}]of word=({literals});
var Raw:array[10]of byte;State:TUSBDeviceState;Setup:TUSBSetupPacket;
  Plan:TUSBControlPlan;Results:array[0..{count}]of dword;
  I,J,Base,Cursor:word;P:^byte;Decoded,Planned:boolean;
begin
  Cursor:=0;
  for I:=0 to {len(rows)-1} do begin
    Base:=I*13;
    State.DeviceAddress:=byte(Inputs[Base]);State.Configuration:=byte(Inputs[Base+1]);
    Raw[0]:=$C3;Raw[9]:=$3C;
    for J:=0 to 7 do Raw[J+1]:=byte(Inputs[Base+5+J]);
    Setup.RequestType:=$A5;Setup.Request:=$5A;Setup.Value:=$1234;Setup.Index:=$5678;Setup.RequestedLength:=$9ABC;
    Plan.Action:=$55;Plan.ResponseLength:=$1357;Plan.ResponseValue:=$2468;Plan.DescriptorLanguage:=$ABCD;
    P:=@Raw[1];if Inputs[Base+4]<>0 then P:=nil;
    Decoded:=USBDecodeSetup(P,Inputs[Base+3],Setup);Planned:=false;
    if Decoded then Planned:=USBPlanStandardDevice(State,Setup,Inputs[Base+2],Plan);
    Results[Cursor]:=0;if Decoded then Results[Cursor]:=1;Inc(Cursor);
    Results[Cursor]:=0;if Planned then Results[Cursor]:=1;Inc(Cursor);
    Results[Cursor]:=Setup.RequestType;Inc(Cursor);Results[Cursor]:=Setup.Request;Inc(Cursor);
    Results[Cursor]:=Setup.Value;Inc(Cursor);Results[Cursor]:=Setup.Index;Inc(Cursor);Results[Cursor]:=Setup.RequestedLength;Inc(Cursor);
    Results[Cursor]:=Plan.Action;Inc(Cursor);Results[Cursor]:=Plan.ResponseLength;Inc(Cursor);
    Results[Cursor]:=Plan.ResponseValue;Inc(Cursor);Results[Cursor]:=Plan.DescriptorLanguage;Inc(Cursor);
    Results[Cursor]:=State.DeviceAddress;Inc(Cursor);Results[Cursor]:=State.Configuration;Inc(Cursor);
    Results[Cursor]:=Raw[0];Inc(Cursor);Results[Cursor]:=Raw[9];Inc(Cursor);
  end;
  Results[{count}]:=${MARKER:X};while true do;
end.
'''
    path=WORK/'input'/f'batch-{index:03d}'/(name+'.mpas');path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(source.replace('\n','\r\n').encode('ascii'))
    return path,expected

def observe(out,name,rows,expected,target):
    symbols={p[2]:int(p[0],16) for line in (out/(name+'.symbols.txt')).read_text().splitlines() if len(p:=line.split())==3}
    raw_addresses=[v for k,v in symbols.items() if k.endswith('_$$_RAW')];assert len(raw_addresses)==1
    raw=raw_addresses[0];reads=[];original=layout.Uc
    def factory(*args,**kwargs):
        cpu=original(*args,**kwargs);set_model=cpu.ctl_set_cpu_model
        def read(uc,access,address,size,value,user):
            if raw+1<=address<raw+9:reads.append((address-raw,size))
        def model(value):set_model(value);cpu.hook_add(UC_HOOK_MEM_READ,read)
        cpu.ctl_set_cpu_model=model;return cpu
    with patch.object(layout,'Uc',factory):actual,stats=layout.observe(out,name,len(expected),MARKER,target)
    assert actual==expected,(target.name,name,[(i,a,b) for i,(a,b) in enumerate(zip(actual,expected)) if a!=b][:12])
    valid=sum(row[3]==8 and not row[4] for row in rows)
    assert reads==[(i,1) for _ in range(valid) for i in range(1,9)],(target.name,name,'decoder read width/order/count',reads[:20],valid)
    stats['setupByteReads']={'validPackets':valid,'byteLoads':len(reads),'traceSha256':digest(reads),'failedDecodesReadNothing':True}
    return stats

def main():
    groups=batches();tracked=['tests/run_usb_setup.py','tests/run_record_layout.py','apc.py',*(p.relative_to(ROOT).as_posix() for p in UNITS)]
    tracked+=sorted(p.relative_to(ROOT).as_posix() for p in (ROOT/'compat').glob('*.py'))
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
        'scope':'Pure exact-eight-byte SETUP parser and bounded standard-device request planner; no USB peripheral or wire protocol, descriptor existence lookup and EP0 transfer engine not yet implemented.',
        'sourceHashes':{p:sha(ROOT/p) for p in tracked},'fpcSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
        'emulator':engine_info(),'datasetSha256':digest(scenarios()),'cases':len(scenarios()),'batches':len(groups),'images':[]}
    output=ROOT/'reports/usb-setup-tests.json'
    try:
        prepared=[prepare(i,rows) for i,rows in enumerate(groups)]
        for name,target in TARGETS.items():
            for index,rows in enumerate(groups):
                source,expected=prepared[index]
                for profile in ('debug','release'):
                    out=WORK/name/f'batch-{index:03d}'/profile;built=apc.build(source,UNITS,out,profile,target=name)
                    stats=observe(out,source.stem,rows,expected,target)
                    report['images'].append({'target':name,'batch':index,'profile':profile,'imageSha256':built['sha256'],'sourceSha256':sha(source),
                        'caseDataSha256':digest(rows),'expectedSha256':digest(expected),'cases':len(rows),'checkedValues':len(expected),
                        'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'execution':stats})
            print(name,len(groups),'batches pass in Debug/Release, exact byte loads and no premature state mutation',flush=True)
        report['summary']={'images':len(report['images']),'casesPerProfile':len(scenarios()),'executedCases':sum(r['cases'] for r in report['images']),'checkedValues':sum(r['checkedValues'] for r in report['images'])}
        report['status']='passed'
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:output.write_bytes((json.dumps(report,indent=2)+'\n').encode())
if __name__=='__main__':main()
