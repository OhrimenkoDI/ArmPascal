"""Standard control state transitions, persistent replies and deferred effects on ARM."""
import json,struct
from datetime import datetime,timezone
import apc
import run_record_layout as layout
import run_usb_descriptors as descriptors
from run_usb_setup import reference as setup_reference
from compat.targets import TARGETS
from compat.corpus import verify_snapshot
from emulator_version import engine_info
ROOT=apc.ROOT;WORK=ROOT/'build/usb-standard-control-tests';MARKER=0x600D0097;BATCH=8
sha=descriptors.sha;digest=descriptors.digest
UNITS=[descriptors.SERVO,*[ROOT/'libraries/usb'/n for n in ('ArmUSBDeviceState.mpas','ArmUSBSetup.mpas','ArmUSBDescriptors.mpas','ArmUSBEP0.mpas','ArmUSBDescriptorTransfer.mpas','ArmUSBStandardControl.mpas')]]

def scenarios():
    rows=[]
    def add(a,c,status,rt,r,v=0,i=0,n=0,success=1,m=64):rows.append((a,c,status,success,m,*struct.pack('<BBHHH',rt,r,v,i,n)))
    for a,c in ((0,0),(7,0),(7,1)):
        for status in (0,1,2,3,4):add(a,c,status,0x80,0,n=2)
        for v in (0,1,7,127,128,255,256,65535):add(a,c,0,0,5,v)
        add(a,c,0,0x80,8,n=1)
        for v in (0,1,2,256):
            for success in (0,1):add(a,c,0,0,9,v,success=success)
        for v,lang,n in ((0x100,0,18),(0x200,0,67),(0x300,0,255),(0x301,0x409,255),(0x302,0x409,0),(0x303,0x411,255),(0x304,0x409,255)):
            add(a,c,0,0x80,6,v,lang,n)
        for rt,r,v,i,n in ((0,0,0,0,2),(0x80,5,7,0,0),(0,5,7,1,0),(0,5,7,0,1),
                          (0,8,0,0,1),(0x80,8,0,0,2),(0,9,1,1,0),(0,9,1,0,1),(0x21,0x20,0,0,7)):
            add(a,c,0,rt,r,v,i,n)
    for m in (8,16,32):add(7,0,0,0x80,6,0x200,0,255,m=m)
    for a,c in ((0,1),(128,0),(7,2)):add(a,c,0,0,5,7)
    return rows

def model(row):
    a,c,status,success,m,*raw=row;rt,r,v,index,req=struct.unpack('<BBHHH',bytes(raw))
    valid=a<=127 and c in (0,1) and (a or not c)
    plan=setup_reference((a,c,status,8,0,*raw));action=plan[7] if valid else 0
    payload=b''
    if action==4:
        found=descriptors.lookup('servo',(v,index))
        if not found[0]:action=0
        else:payload=bytes(found[3:])[:req]
    elif action==1:payload=plan[9].to_bytes(plan[8],'little')
    gen=2 if valid else 1;phase=(3 if not req else 1) if action else (5 if valid else 0)
    ap=int(action==2);cp=int(action==3);deferred=v if ap else 0;pending=v if cp else 0
    def snap():return [phase,a,c,ap,cp,deferred,pending,gen,0,int(a<=127 and c==1 and a!=0)]
    output=[int(bool(action)),*snap()];complete=2
    if cp:
        complete=success;cp=0;pending=0
        if success:c=v
        else:phase=5;gen+=1
    output += [complete,*snap()]
    packets=[]
    if action and not(action==3 and not success):
        if not req:packets=[(2,1,0,b'')]
        else:
            chunks=[payload[i:i+m] for i in range(0,len(payload),m)]
            if len(payload)<req and len(payload)%m==0:chunks.append(b'')
            packets=[(1,1^(i&1),i*m,b) for i,b in enumerate(chunks)]
    for kind,pid,offset,data in packets:
        output += [kind,pid,offset,len(data),gen,*data,a,c]
        if ap:a=v;ap=0;deferred=0
        output += [a,c]
    if packets:phase=4
    return output+snap()+[0,0],len(packets)

def reference(row):return model(row)[0]
def batches():
    rows=scenarios();return [rows[i:i+BATCH] for i in range(0,len(rows),BATCH)]

HELPERS='''
procedure Check(Value:boolean);
begin inc(Checks);if not Value then begin inc(Errors);if FirstError=0 then FirstError:=Checks;end;end;
function SameFlow(A,B:TUSBEP0Flow):boolean;
begin result:=(A.Phase=B.Phase)and(A.Pending=B.Pending)and(A.NeedZLP=B.NeedZLP)and
 (A.NextPID=B.NextPID)and(A.MaxPacket=B.MaxPacket)and(A.Requested=B.Requested)and
 (A.Total=B.Total)and(A.Sent=B.Sent)and(A.PendingLength=B.PendingLength)and(A.Generation=B.Generation);end;
function SameControl(A,B:TUSBStandardControl):boolean;
begin result:=SameFlow(A.Transfer.Flow,B.Transfer.Flow)and
 (A.Transfer.View.Address=B.Transfer.View.Address)and(A.Transfer.View.Count=B.Transfer.View.Count)and
 (A.State.DeviceAddress=B.State.DeviceAddress)and(A.State.Configuration=B.State.Configuration)and
 (A.Reply0=B.Reply0)and(A.Reply1=B.Reply1)and(A.DeferredAddress=B.DeferredAddress)and
 (A.PendingConfiguration=B.PendingConfiguration)and(A.AddressPending=B.AddressPending)and
 (A.ConfigurationPending=B.ConfigurationPending);end;
function SamePacket(A,B:TUSBEP0Packet):boolean;
begin result:=(A.Kind=B.Kind)and(A.PID=B.PID)and(A.Offset=B.Offset)and(A.Count=B.Count)and(A.Generation=B.Generation);end;
procedure Put(V:dword);begin Results[Cursor]:=V;inc(Cursor);end;
procedure PutBool(V:boolean);begin if V then Put(1)else Put(0);end;
procedure Snapshot;
begin Put(Control.Transfer.Flow.Phase);Put(Control.State.DeviceAddress);Put(Control.State.Configuration);
 Put(Control.AddressPending);Put(Control.ConfigurationPending);Put(Control.DeferredAddress);
 Put(Control.PendingConfiguration);Put(Control.Transfer.Flow.Generation);Put(Control.Transfer.Flow.Pending);
 PutBool(USBStateConfigured(Control.State));end;
function Request(RT,R:byte;V,Idx,N:word):boolean;
begin Raw[0]:=RT;Raw[1]:=R;Raw[2]:=byte(V and $FF);Raw[3]:=byte(V shr 8);
 Raw[4]:=byte(Idx and $FF);Raw[5]:=byte(Idx shr 8);Raw[6]:=byte(N and $FF);Raw[7]:=byte(N shr 8);
 result:=USBStandardSetup(Control,Catalog,@Raw,8,64,3);end;
procedure StatusIN;
begin Check(USBStandardNextIN(Control,nil,0,Packet));Check(Packet.Kind=2);Check(Packet.Count=0);
 Check(USBStandardAckIN(Control,Packet));Check(not USBStandardAckIN(Control,Packet));end;
procedure ReadReply(Expected:byte);
begin Check(USBStandardNextIN(Control,@Buffer[1],64,Packet));Check(Buffer[1]=Expected);
 Check(USBStandardAckIN(Control,Packet));Check(USBStandardStatusOUT(Control,Control.Transfer.Flow.Generation,0));end;
procedure Lifecycle;
var Old:TUSBEP0Packet;Generation:dword;P:TUSBEP0Packet;
begin
 USBStandardInit(Control);Check(USBStandardValid(Control));
 Check(Request(0,5,7,0,0));Check(Control.State.DeviceAddress=0);
 Check(USBStandardNextIN(Control,nil,0,Packet));Old:=Packet;
 Bad:=Packet;Bad.Generation:=Bad.Generation xor 1;Saved:=Control;
 Check(not USBStandardAckIN(Control,Bad));Check(SameControl(Control,Saved));
 Check(USBStandardAckIN(Control,Packet));Check(Control.State.DeviceAddress=7);
 Check(not USBStandardAckIN(Control,Packet));Check(Control.State.DeviceAddress=7);
 Check(Request($80,0,0,0,2));
 Check(Control.Transfer.View.Address=dword(@Control.Reply0));Check(Control.Reply0=3);Check(Control.Reply1=0);
 Saved:=Control;P:=Packet;
 Check(not USBStandardNextIN(Control,TUSBDescriptorBytePointer(dword(@Control.State)),64,Packet));
 Check(SameControl(Control,Saved));Check(SamePacket(Packet,P));
 Check(not USBStandardNextIN(Control,nil,64,Packet));Check(SameControl(Control,Saved));
 Check(not USBStandardNextIN(Control,@Buffer[1],1,Packet));Check(SameControl(Control,Saved));
 for K:=0 to 7 do Raw[K]:=$FF;
 Check(USBStandardNextIN(Control,@Buffer[1],64,Packet));Check(Buffer[1]=3);Check(Buffer[2]=0);Old:=Packet;
 USBStandardReset(Control);Check(Control.State.DeviceAddress=0);Check(Control.State.Configuration=0);
 Check(not USBStandardAckIN(Control,Old));Check(USBStandardValid(Control));
 Check(Request(0,5,127,0,0));Check(USBStandardNextIN(Control,nil,0,Old));
 Check(Request($80,6,$100,0,18));Check(Control.AddressPending=0);
 Check(not USBStandardAckIN(Control,Old));Check(Control.State.DeviceAddress=0);
 Check(USBStandardNextIN(Control,@Buffer[1],64,Packet));
 Check(USBStandardStatusOUT(Control,Control.Transfer.Flow.Generation,0));Check(Control.State.DeviceAddress=0);
 Check(Request(0,5,5,0,0));StatusIN;Check(Control.State.DeviceAddress=5);
 Check(Request(0,9,1,0,0));Generation:=Control.Transfer.Flow.Generation;Saved:=Control;
 Check(not USBStandardNextIN(Control,nil,0,Packet));Check(SameControl(Control,Saved));
 Check(not USBStandardCompleteConfiguration(Control,Generation xor 1,true));Check(SameControl(Control,Saved));
 Check(Request($80,8,0,0,1));Saved:=Control;
 Check(not USBStandardCompleteConfiguration(Control,Generation,true));Check(SameControl(Control,Saved));ReadReply(0);
 Check(Request(0,9,1,0,0));Generation:=Control.Transfer.Flow.Generation;
 Check(USBStandardCompleteConfiguration(Control,Generation,true));Check(Control.State.Configuration=1);
 Check(not USBStandardCompleteConfiguration(Control,Generation,true));
 Check(Request($80,8,0,0,1));ReadReply(1);Check(Control.State.Configuration=1);
 Check(not Request(0,5,9,0,0));Check(Control.State.DeviceAddress=5);Check(Control.State.Configuration=1);
 Check(Request(0,9,0,0,0));Check(not USBStandardCompleteConfiguration(Control,Control.Transfer.Flow.Generation,false));
 Check(Control.State.Configuration=1);Check(Control.Transfer.Flow.Phase=USB_EP0_STALLED);
 USBStandardAbort(Control);Check(Control.State.DeviceAddress=5);Check(Control.State.Configuration=1);
 Check(Request(0,9,0,0,0));Check(USBStandardCompleteConfiguration(Control,Control.Transfer.Flow.Generation,true));
 Check(Control.State.Configuration=0);StatusIN;
 Check(Request(0,5,0,0,0));Check(Control.State.DeviceAddress=5);StatusIN;Check(Control.State.DeviceAddress=0);
 Check(not Request($80,0,0,0,2));
 Check(Request(0,5,7,0,0));Saved:=Control;
 Check(not USBStandardSetup(Control,Catalog,@Raw,7,64,0));Check(SameControl(Control,Saved));
 Check(not USBStandardSetup(Control,Catalog,nil,8,64,0));Check(SameControl(Control,Saved));
 Check(not USBStandardSetup(Control,Catalog,@Raw,8,63,0));Check(SameControl(Control,Saved));
 Control.AddressPending:=2;Check(not USBStandardValid(Control));
 Check(not USBStandardNextIN(Control,nil,0,Packet));USBStandardReset(Control);Check(USBStandardValid(Control));
end;
'''

def prepare(index,rows):
    expected=[v for r in rows for v in reference(r)]+[0,0];count=len(expected);name=f'USBStandardControlProbe{index:03d}'
    literals=','.join(str(v) for r in rows for v in (*r,model(r)[1]))
    assignments='\n'.join(f'Catalog.{field}.Address:=dword(@{n});Catalog.{field}.Capacity:=SizeOf({n});' for field,n in zip(
      ('Device','Configuration','Languages','Manufacturer','Product','Serial'),('device_dsc','configDescriptor1','strd1','strd2','strd3','strd4')))
    source=f'''program {name};uses USBdsc,ArmUSBDeviceState,ArmUSBSetup,ArmUSBDescriptors,ArmUSBEP0,ArmUSBDescriptorTransfer,ArmUSBStandardControl;
const Inputs:array[{len(rows)*14}]of word=({literals});
var Catalog:TUSBDescriptorCatalog;Control,Saved:TUSBStandardControl;Packet,Retry,Bad:TUSBEP0Packet;
 Raw:array[8]of byte;Buffer:array[66]of byte;Again:array[64]of byte;
 Results:array[0..{count}]of dword;Errors,Checks,FirstError:dword;I,J,K,B,Cursor,N:word;Ok:boolean;
{HELPERS}
begin {assignments}
 Catalog.TextLanguage:=$409;Cursor:=0;
 for I:=0 to {len(rows)-1} do begin
  Errors:=0;FirstError:=0;Checks:=0;B:=I*14;N:=Inputs[B+13];USBStandardInit(Control);
  Control.State.DeviceAddress:=byte(Inputs[B]);Control.State.Configuration:=byte(Inputs[B+1]);
  for K:=0 to 7 do Raw[K]:=byte(Inputs[B+5+K]);
  Ok:=USBStandardSetup(Control,Catalog,@Raw,8,Inputs[B+4],Inputs[B+2]);PutBool(Ok);Snapshot;
  if Control.ConfigurationPending<>0 then begin
   Saved:=Control;Check(not USBStandardNextIN(Control,nil,0,Packet));Check(SameControl(Control,Saved));
   Check(not USBStandardCompleteConfiguration(Control,Control.Transfer.Flow.Generation xor 1,true));Check(SameControl(Control,Saved));
   PutBool(USBStandardCompleteConfiguration(Control,Control.Transfer.Flow.Generation,Inputs[B+3]<>0));
  end else Put(2);
  Snapshot;
  if N<>0 then for J:=0 to N-1 do begin
   for K:=0 to 65 do Buffer[K]:=$A5;Buffer[0]:=$C3;Buffer[65]:=$3C;
   Check(USBStandardNextIN(Control,@Buffer[1],64,Packet));Saved:=Control;
   Check(USBStandardNextIN(Control,@Again,64,Retry));Check(SamePacket(Packet,Retry));Check(SameControl(Control,Saved));
   Put(Packet.Kind);Put(Packet.PID);Put(Packet.Offset);Put(Packet.Count);Put(Packet.Generation);
   if Packet.Count<>0 then for K:=0 to Packet.Count-1 do begin Put(Buffer[K+1]);Check(Buffer[K+1]=Again[K]);end;
   Check(Buffer[0]=$C3);Check(Buffer[65]=$3C);
   for K:=Packet.Count+1 to 64 do Check(Buffer[K]=$A5);
   Put(Control.State.DeviceAddress);Put(Control.State.Configuration);
   Bad:=Packet;Bad.Generation:=Bad.Generation xor 1;
   Check(not USBStandardAckIN(Control,Bad));Check(SameControl(Control,Saved));
   Check(USBStandardAckIN(Control,Packet));
   Put(Control.State.DeviceAddress);Put(Control.State.Configuration);
   Saved:=Control;Check(not USBStandardAckIN(Control,Packet));Check(SameControl(Control,Saved));
  end;
  if (N<>0)and((Raw[6]<>0)or(Raw[7]<>0)) then
   Check(USBStandardStatusOUT(Control,Control.Transfer.Flow.Generation,0));
  Snapshot;Put(Errors);Put(FirstError);
 end;
 Errors:=0;FirstError:=0;Checks:=0;Lifecycle;Put(Errors);Put(FirstError);
 Results[{count}]:=${MARKER:X};while true do;end.
'''
    path=WORK/'input'/f'batch-{index:03d}'/(name+'.mpas');path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(source.replace('\n','\r\n').encode());return path,expected

def main():
    assert sha(descriptors.SERVO)==descriptors.LEGACY[descriptors.SERVO];verify_snapshot(descriptors.SERVO.parent)
    tracked=['tests/run_usb_standard_control.py','tests/run_usb_setup.py','tests/run_usb_descriptors.py','tests/run_record_layout.py','apc.py',*[p.relative_to(ROOT).as_posix() for p in UNITS[1:]]]
    tracked+=sorted(p.relative_to(ROOT).as_posix() for p in (ROOT/'compat').glob('*.py'))
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
      'scope':'Pure device-standard GET_STATUS/SET_ADDRESS/GET_DESCRIPTOR/GET_CONFIGURATION/SET_CONFIGURATION controller; simulated explicit class-operation outcomes, no class implementation, OTG registers or wire protocol.',
      'sourceHashes':{p:sha(ROOT/p) for p in tracked},'legacyHashes':{descriptors.SERVO.relative_to(ROOT).as_posix():sha(descriptors.SERVO)},
      'fpcSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),'emulator':engine_info(),'datasetSha256':digest(scenarios()),'images':[]}
    output=ROOT/'reports/usb-standard-control-tests.json';groups=batches()
    try:
        prepared=[prepare(i,rows) for i,rows in enumerate(groups)]
        for target in TARGETS.values():
            for index,rows in enumerate(groups):
                source,expected=prepared[index]
                for profile in ('debug','release'):
                    out=WORK/target.name/f'batch-{index:03d}'/profile;built=apc.build(source,UNITS,out,profile,target=target.name)
                    actual,stats=layout.observe(out,source.stem,len(expected),MARKER,target)
                    assert actual==expected,(target.name,index,profile,[(i,a,b) for i,(a,b) in enumerate(zip(actual,expected)) if a!=b][:16])
                    report['images'].append({'target':target.name,'batch':index,'profile':profile,'imageSha256':built['sha256'],
                      'sourceSha256':sha(source),'expectedSha256':digest(expected),'caseDataSha256':digest(rows),'cases':len(rows),
                      'checkedValues':len(expected),'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'execution':stats})
            print(target.name,'standard requests and deferred effects pass Debug/Release',flush=True)
        report['summary']={'images':len(report['images']),'scenarios':len(scenarios()),'checkedValues':sum(r['checkedValues'] for r in report['images'])};report['status']='passed'
        verify_snapshot(descriptors.SERVO.parent)
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:output.write_bytes((json.dumps(report,indent=2)+'\n').encode())
if __name__=='__main__':main()
