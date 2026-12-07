"""Integrated SETUP/descriptor/EP0 read path; compare every returned payload byte."""
import json,struct,hashlib
from unittest.mock import patch
from datetime import datetime,timezone
import apc
import run_record_layout as layout
import run_usb_descriptors as descriptors
from compat.targets import TARGETS
from compat.corpus import verify_snapshot
from emulator_version import engine_info
from unicorn import UC_HOOK_CODE,UC_HOOK_MEM_READ,UC_HOOK_MEM_WRITE,UC_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R3,UC_ARM_REG_LR
ROOT=apc.ROOT;WORK=ROOT/'build/usb-descriptor-transfer-tests';MARKER=0x600D0096;BATCH=8
sha=descriptors.sha;digest=descriptors.digest
UNITS=[descriptors.SERVO,*[ROOT/'libraries/usb'/n for n in ('ArmUSBDeviceState.mpas','ArmUSBSetup.mpas','ArmUSBDescriptors.mpas','ArmUSBEP0.mpas','ArmUSBDescriptorTransfer.mpas')]]

def scenarios():
    rows=[(v,0 if v in (0x100,0x200,0x300) else 0x409,n,64) for v in (0x100,0x200,0x300,0x301,0x302,0x303) for n in (0,1,2,8,9,18,63,64,65,67,255,65535)]
    rows += [(0x200,0,n,m) for m in (8,16,32) for n in (64,65,255)]
    rows += [(0x302,0x409,255,m) for m in (8,16,32)]
    return [(*r,i%2) for i,r in enumerate(rows)]

def packet_list(row):
    v,lang,req,m,lost=row;kind,idx=divmod(v,256);slot=kind-1 if kind in (1,2) else 2+idx
    raw=descriptors.specs('servo')[slot][:req]
    if not req:return [(2,1,0,0,2,b'')]
    chunks=[raw[i:i+m] for i in range(0,len(raw),m)]
    if len(raw)<req and len(raw)%m==0:chunks.append(b'')
    return [(1,1^(i&1),i*m,len(b),2,b) for i,b in enumerate(chunks)]

def reference(row):
    packets=packet_list(row);total=sum(p[3] for p in packets)
    return [v for p in packets for v in (*p[:5],*p[5])]+[0,0,4,total,0,2,0xC3,0x3C]

def batches():
    rows=scenarios();return [rows[i:i+BATCH] for i in range(0,len(rows),BATCH)]

HELPERS='''
procedure Check(Value:boolean);
begin inc(Checks);if not Value then begin inc(Errors);if FirstError=0 then FirstError:=Checks;end;end;
function SameFlow(A,B:TUSBEP0Flow):boolean;
begin result:=(A.Phase=B.Phase)and(A.Pending=B.Pending)and(A.NeedZLP=B.NeedZLP)and
 (A.NextPID=B.NextPID)and(A.MaxPacket=B.MaxPacket)and(A.Requested=B.Requested)and
 (A.Total=B.Total)and(A.Sent=B.Sent)and(A.PendingLength=B.PendingLength)and(A.Generation=B.Generation);end;
function SameTransfer(A,B:TUSBDescriptorTransfer):boolean;
begin result:=SameFlow(A.Flow,B.Flow)and(A.View.Address=B.View.Address)and(A.View.Count=B.View.Count);end;
function SamePacket(A,B:TUSBEP0Packet):boolean;
begin result:=(A.Kind=B.Kind)and(A.PID=B.PID)and(A.Offset=B.Offset)and(A.Count=B.Count)and(A.Generation=B.Generation);end;
procedure MakeSetup(Value,Language,Requested:word);
begin Raw[0]:=$80;Raw[1]:=6;Raw[2]:=byte(Value and $FF);Raw[3]:=byte(Value shr 8);
 Raw[4]:=byte(Language and $FF);Raw[5]:=byte(Language shr 8);Raw[6]:=byte(Requested and $FF);Raw[7]:=byte(Requested shr 8);end;
procedure Refuse(Destination:^byte;Capacity:word);
var S:TUSBDescriptorTransfer;P:TUSBEP0Packet;
begin S:=Transfer;P:=Packet;Check(not USBDescriptorTransferNextIN(Transfer,Destination,Capacity,Packet));
 Check(SameTransfer(Transfer,S));Check(SamePacket(Packet,P));end;
procedure Lifecycle;
var Old:TUSBEP0Packet;S:TUSBDescriptorTransfer;
begin
 USBDescriptorTransferInit(Transfer);MakeSetup($200,0,255);
 Check(USBDescriptorTransferSetup(Transfer,State,Catalog,@Raw,8,64));
 Refuse(nil,64);Refuse(@Buffer[1],0);
 Check(USBDescriptorTransferNextIN(Transfer,@Buffer[1],64,Packet));Old:=Packet;S:=Transfer;
 Check(not USBDescriptorTransferSetup(Transfer,State,Catalog,@Raw,7,64));Check(SameTransfer(Transfer,S));
 Check(not USBDescriptorTransferSetup(Transfer,State,Catalog,nil,8,64));Check(SameTransfer(Transfer,S));
 Check(not USBDescriptorTransferSetup(Transfer,State,Catalog,@Raw,8,63));Check(SameTransfer(Transfer,S));
 Check(USBDescriptorTransferSetup(Transfer,State,Catalog,@Raw,8,64));
 Check(USBDescriptorTransferNextIN(Transfer,@Buffer[1],64,Packet));S:=Transfer;
 Check(not USBDescriptorTransferAckIN(Transfer,Old));Check(SameTransfer(Transfer,S));
 Raw[1]:=$FF;Check(not USBDescriptorTransferSetup(Transfer,State,Catalog,@Raw,8,64));
 Check(Transfer.Flow.Phase=USB_EP0_STALLED);Check(Transfer.View.Address=0);Check(Transfer.View.Count=0);
 Refuse(@Buffer[1],64);Check(not USBDescriptorTransferAckIN(Transfer,Packet));
 MakeSetup($304,$409,255);Check(not USBDescriptorTransferSetup(Transfer,State,Catalog,@Raw,8,64));
 Check(Transfer.Flow.Phase=USB_EP0_STALLED);
 MakeSetup($302,$411,255);Check(not USBDescriptorTransferSetup(Transfer,State,Catalog,@Raw,8,64));
 MakeSetup($200,0,255);Check(USBDescriptorTransferSetup(Transfer,State,Catalog,@Raw,8,64));
 Check(USBDescriptorTransferNextIN(Transfer,@Buffer[1],64,Packet));Old:=Packet;
 USBDescriptorTransferAbort(Transfer);Check(Transfer.Flow.Phase=USB_EP0_IDLE);
 Check(Transfer.View.Address=0);Check(Transfer.View.Count=0);Check(not USBDescriptorTransferAckIN(Transfer,Old));
 Check(State.DeviceAddress=0);Check(State.Configuration=0);
end;
'''

def prepare(index,rows):
    expected=[v for r in rows for v in reference(r)]+[0,0];count=len(expected)
    name=f'USBDescriptorTransferProbe{index:03d}'
    literals=','.join(str(v) for r in rows for v in (*r,len(packet_list(r))))
    assignments='\n'.join(f'Catalog.{field}.Address:=dword(@{n});Catalog.{field}.Capacity:=SizeOf({n});' for field,n in zip(
      ('Device','Configuration','Languages','Manufacturer','Product','Serial'),('device_dsc','configDescriptor1','strd1','strd2','strd3','strd4')))
    source=f'''program {name};uses USBdsc,ArmUSBDeviceState,ArmUSBSetup,ArmUSBDescriptors,ArmUSBEP0,ArmUSBDescriptorTransfer;
const Inputs:array[{len(rows)*6}]of word=({literals});
var Catalog:TUSBDescriptorCatalog;State:TUSBDeviceState;Transfer,Saved:TUSBDescriptorTransfer;
 Packet,Retry,Bad:TUSBEP0Packet;Raw:array[8]of byte;Buffer:array[66]of byte;Again:array[64]of byte;
 Results:array[0..{count}]of dword;Errors,Checks,FirstError:dword;I,J,K,B,C,N:word;Lost:boolean;
{HELPERS}
begin
 {assignments}
 Catalog.TextLanguage:=$409;USBStateReset(State);C:=0;
 for I:=0 to {len(rows)-1} do begin
  Errors:=0;FirstError:=0;Checks:=0;B:=I*6;N:=Inputs[B+5];Lost:=Inputs[B+4]<>0;
  USBDescriptorTransferInit(Transfer);MakeSetup(Inputs[B],Inputs[B+1],Inputs[B+2]);
  Check(dword(@Transfer.View)-dword(@Transfer)=20);Check(SizeOf(Packet)=12);
  Check(dword(@Packet.Count)-dword(@Packet)=4);
  Check(USBDescriptorTransferSetup(Transfer,State,Catalog,@Raw,8,Inputs[B+3]));
  for J:=0 to N-1 do begin
   for K:=0 to 65 do Buffer[K]:=$A5;Buffer[0]:=$C3;Buffer[65]:=$3C;
   Check(USBDescriptorTransferNextIN(Transfer,@Buffer[1],64,Packet));
   if Packet.Count<>0 then begin
    for K:=0 to 63 do Again[K]:=$5A;
    Refuse(nil,64);Refuse(@Again,Packet.Count-1);
    for K:=0 to 63 do Check(Again[K]=$5A);
    Refuse(TUSBDescriptorBytePointer(Transfer.View.Address),64);
    Refuse(TUSBDescriptorBytePointer(dword(@Transfer)),64);
    Refuse(TUSBDescriptorBytePointer(dword(@Packet)),64);
    if Packet.Count>1 then Refuse(TUSBDescriptorBytePointer($FFFFFFFF),64);
   end;
   Saved:=Transfer;Check(USBDescriptorTransferNextIN(Transfer,@Again,64,Retry));
   Check(SamePacket(Packet,Retry));Check(SameTransfer(Transfer,Saved));
   Results[C]:=Packet.Kind;inc(C);Results[C]:=Packet.PID;inc(C);
   Results[C]:=Packet.Offset;inc(C);Results[C]:=Packet.Count;inc(C);Results[C]:=Packet.Generation;inc(C);
   if Packet.Count<>0 then for K:=0 to Packet.Count-1 do begin
    Results[C]:=Buffer[K+1];inc(C);Check(Buffer[K+1]=Again[K]);
   end else begin
    Check(USBDescriptorTransferNextIN(Transfer,nil,0,Retry));Check(SamePacket(Packet,Retry));
   end;
   for K:=Packet.Count+1 to 64 do Check(Buffer[K]=$A5);
   Check(Buffer[0]=$C3);Check(Buffer[65]=$3C);
   Bad:=Packet;Bad.Generation:=Bad.Generation xor 1;
   Check(not USBDescriptorTransferAckIN(Transfer,Bad));Check(SameTransfer(Transfer,Saved));
   if Lost and(J=N-1)and(Inputs[B+2]<>0) then
    Check(USBDescriptorTransferStatusOUT(Transfer,Transfer.Flow.Generation,0))
   else Check(USBDescriptorTransferAckIN(Transfer,Packet));
  end;
  if Inputs[B+2]<>0 then Check(USBDescriptorTransferStatusOUT(Transfer,Transfer.Flow.Generation,0));
  Check(State.DeviceAddress=0);Check(State.Configuration=0);
  Results[C]:=Errors;inc(C);Results[C]:=FirstError;inc(C);Results[C]:=Transfer.Flow.Phase;inc(C);
  Results[C]:=Transfer.Flow.Sent;inc(C);Results[C]:=Transfer.Flow.Pending;inc(C);
  Results[C]:=Transfer.Flow.Generation;inc(C);Results[C]:=Buffer[0];inc(C);Results[C]:=Buffer[65];inc(C);
 end;
 Errors:=0;FirstError:=0;Checks:=0;Lifecycle;Results[C]:=Errors;inc(C);Results[C]:=FirstError;
 Results[{count}]:=${MARKER:X};while true do;end.
'''
    path=WORK/'input'/f'batch-{index:03d}'/(name+'.mpas');path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(source.replace('\n','\r\n').encode());return path,expected

def observe(out,name,count,target):
    symbols={p[2]:int(p[0],16) for line in (out/(name+'.symbols.txt')).read_text().splitlines() if len(p:=line.split())==3}
    entries=[v for k,v in symbols.items() if '_$$_USBDESCRIPTORTRANSFERNEXTIN$' in k]
    assert len(entries)==1,entries
    original=layout.Uc;active=[];audit={'calls':0,'refusedWithoutPayloadAccess':0,'zeroBytePackets':0,'payloadByteReads':0,'payloadByteWrites':0}
    def factory(*args,**kwargs):
        cpu=original(*args,**kwargs);model=cpu.ctl_set_cpu_model
        def code(uc,pc,size,user):
            if active and pc==active[0]['return']:
                call=active.pop();ok=bool(uc.reg_read(UC_ARM_REG_R0)&255);audit['calls']+=1
                if not ok:
                    assert not call['reads'] and not call['writes'],('failed copy touched payload',call)
                    audit['refusedWithoutPayloadAccess']+=1
                else:
                    raw=bytes(uc.mem_read(call['packet'],12));offset,n=struct.unpack_from('<HH',raw,2)
                    assert call['reads']==[(call['source']+offset+i,1) for i in range(n)],('source read bounds',call,n)
                    assert call['writes']==[(call['dest']+i,1) for i in range(n)],('destination write bounds',call,n)
                    audit['payloadByteReads']+=n;audit['payloadByteWrites']+=n
                    if not n:audit['zeroBytePackets']+=1
            if pc==entries[0]:
                assert not active,'unexpected recursion'
                context=uc.reg_read(UC_ARM_REG_R0);address,n=struct.unpack('<IH',bytes(uc.mem_read(context+20,6)))
                active.append({'return':uc.reg_read(UC_ARM_REG_LR)&~1,'source':address,'span':n,
                  'dest':uc.reg_read(UC_ARM_REG_R1),'packet':uc.reg_read(UC_ARM_REG_R3),'reads':[],'writes':[]})
        def memory(uc,kind,addr,size,value,user):
            if not active:return
            call=active[0]
            if call['source']<=addr<call['source']+call['span']:
                assert kind!=UC_MEM_WRITE,'source descriptor modified'
                call['reads'].append((addr,size))
            if kind==UC_MEM_WRITE and call['dest']<=addr<call['dest']+64:call['writes'].append((addr,size))
        def set_model(value):
            model(value);cpu.hook_add(UC_HOOK_CODE,code);cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory)
        cpu.ctl_set_cpu_model=set_model;return cpu
    with patch.object(layout,'Uc',factory):actual,stats=layout.observe(out,name,count,MARKER,target)
    assert not active and audit['calls']>0
    stats['payloadAccess']=audit;return actual,stats

def main():
    assert sha(descriptors.SERVO)==descriptors.LEGACY[descriptors.SERVO];verify_snapshot(descriptors.SERVO.parent)
    tracked=['tests/run_usb_descriptor_transfer.py','tests/run_usb_descriptors.py','tests/run_record_layout.py','apc.py',*[p.relative_to(ROOT).as_posix() for p in UNITS[1:]]]
    tracked+=sorted(p.relative_to(ROOT).as_posix() for p in (ROOT/'compat').glob('*.py'))
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
      'scope':'Integrated descriptor-read SETUP/catalog/EP0 with bounded payload copies; no SET_ADDRESS/SET_CONFIGURATION actions, control-write, CDC, USB peripheral or wire protocol.',
      'sourceHashes':{p:sha(ROOT/p) for p in tracked},'legacyHashes':{descriptors.SERVO.relative_to(ROOT).as_posix():sha(descriptors.SERVO)},
      'fpcSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),'emulator':engine_info(),'datasetSha256':digest(scenarios()),'images':[]}
    output=ROOT/'reports/usb-descriptor-transfer-tests.json';groups=batches()
    try:
        prepared=[prepare(i,rows) for i,rows in enumerate(groups)]
        for target in TARGETS.values():
            for index,rows in enumerate(groups):
                source,expected=prepared[index]
                for profile in ('debug','release'):
                    out=WORK/target.name/f'batch-{index:03d}'/profile;built=apc.build(source,UNITS,out,profile,target=target.name)
                    actual,stats=observe(out,source.stem,len(expected),target)
                    assert actual==expected,(target.name,index,profile,[(i,a,b) for i,(a,b) in enumerate(zip(actual,expected)) if a!=b][:16])
                    report['images'].append({'target':target.name,'batch':index,'profile':profile,'imageSha256':built['sha256'],
                      'sourceSha256':sha(source),'expectedSha256':digest(expected),'caseDataSha256':digest(rows),'cases':len(rows),
                      'checkedValues':len(expected),'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'execution':stats})
            print(target.name,'descriptor transfer byte sequences pass Debug/Release',flush=True)
        report['summary']={'images':len(report['images']),'scenarios':len(scenarios()),'checkedValues':sum(r['checkedValues'] for r in report['images'])};report['status']='passed'
        verify_snapshot(descriptors.SERVO.parent)
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:output.write_bytes((json.dumps(report,indent=2)+'\n').encode())
if __name__=='__main__':main()
