"""Independent packet-list oracle for pure USB EP0 control-read flow on ARM."""
import hashlib,json
from datetime import datetime,timezone
import apc
import run_record_layout as layout
from compat.targets import TARGETS
from emulator_version import engine_info

ROOT=apc.ROOT;WORK=ROOT/'build/usb-ep0-tests';MARKER=0x600D0094;BATCH=8
UNITS=[ROOT/'libraries/usb/ArmUSBEP0.mpas']
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
digest=lambda x:hashlib.sha256(json.dumps(x,separators=(',',':')).encode()).hexdigest()

def scenarios():
    rows=[]
    for m in (8,16,32,64):
        for req,avail in ((0,0),(1,0),(1,1),(m,m),(m+1,m),(m+1,m+1),
                          (2*m+1,2*m),(2*m+1,m-1),(2*m+1,0xFFFFFFFF)):
            for lost in (0,1):rows.append((req,avail,m,lost,0))
        # Valid boundary states seed Sent to skip thousands of prior packets.
        for lost in (0,1):rows.append((65535,0xFFFFFFFF,m,lost,65535//m*m))
        rows.append((65535,65535//m*m,m,1,65535//m*m))
    return rows

def packets(row):
    req,avail,m,lost,seed=row;total=min(req,avail)
    if not req:return [(2,1,0,0,2)]
    offsets=list(range(seed,total,m))
    lengths=[min(m,total-i) for i in offsets]
    if total<req and total%m==0:offsets.append(total);lengths.append(0)
    return [(1,1^((seed//m+i)&1),offset,n,2) for i,(offset,n) in enumerate(zip(offsets,lengths))]

def reference(row):
    stream=packets(row);h=5381
    for packet in stream:
        for v in packet:h=(h*33+v)&0xFFFFFFFF
    req,avail,m,lost,seed=row;total=min(req,avail)
    pid=1 if not req else stream[-1][1]^1
    return [v for packet in stream for v in packet]+[0,0,h,len(stream),total,4,total,1,0,pid,2]

def batches():
    rows=scenarios();return [rows[i:i+BATCH] for i in range(0,len(rows),BATCH)]

HELPERS='''
procedure Check(Value:boolean);
begin inc(Checks);if not Value then begin inc(Errors);if FirstError=0 then FirstError:=Checks;end;end;
function SameFlow(A,B:TUSBEP0Flow):boolean;
begin result:=(A.Phase=B.Phase)and(A.Pending=B.Pending)and(A.NeedZLP=B.NeedZLP)and
 (A.NextPID=B.NextPID)and(A.MaxPacket=B.MaxPacket)and(A.Requested=B.Requested)and
 (A.Total=B.Total)and(A.Sent=B.Sent)and(A.PendingLength=B.PendingLength)and
 (A.Generation=B.Generation)and(A.WriteRequest=B.WriteRequest);end;
function SamePacket(A,B:TUSBEP0Packet):boolean;
begin result:=(A.Kind=B.Kind)and(A.PID=B.PID)and(A.Offset=B.Offset)and(A.Count=B.Count)and(A.Generation=B.Generation);end;
procedure Mix(V:dword);begin Hash:=Hash*33+V;end;
procedure RejectPacket;
begin Saved:=Flow;Check(not USBEP0AckIN(Flow,Bad));Check(SameFlow(Flow,Saved));end;
procedure CheckBadTokens;
begin
 Bad:=Packet;Bad.Generation:=Bad.Generation xor 1;RejectPacket;
 Bad:=Packet;Bad.Offset:=Bad.Offset xor 1;RejectPacket;
 Bad:=Packet;Bad.Count:=Bad.Count xor 1;RejectPacket;
 Bad:=Packet;Bad.PID:=Bad.PID xor 1;RejectPacket;
 Bad:=Packet;Bad.Kind:=Bad.Kind xor 3;RejectPacket;
end;
procedure Lifecycle;
var K:word;OldGeneration:dword;
begin
 USBEP0Init(Flow);Check(USBEP0Valid(Flow));Check(Flow.Generation=1);
 Check(not USBEP0NextIN(Flow,Packet));Check(not USBEP0StatusOUT(Flow,1,0));
 Check(USBEP0StartRead(Flow,65,64,64));Check(USBEP0NextIN(Flow,Packet));OldPacket:=Packet;
 Saved:=Flow;
 for K:=0 to 70 do if (K<>8)and(K<>16)and(K<>32)and(K<>64) then begin
   Check(not USBEP0StartRead(Flow,3,3,K));Check(SameFlow(Flow,Saved));
 end;
 Check(not USBEP0StartRead(Flow,3,3,65535));Check(SameFlow(Flow,Saved));
 Check(not USBEP0StatusOUT(Flow,Flow.Generation,0));Check(SameFlow(Flow,Saved));
 Check(USBEP0StartRead(Flow,65,64,64));Check(USBEP0NextIN(Flow,Packet));
 Bad:=OldPacket;RejectPacket;Check(USBEP0AckIN(Flow,Packet));
 Check(Flow.Phase=USB_EP0_DATA_IN);Check(Flow.NeedZLP=1);
 Saved:=Flow;Check(not USBEP0StatusOUT(Flow,Flow.Generation,0));Check(SameFlow(Flow,Saved));
 Check(USBEP0NextIN(Flow,Packet));Check(Packet.Count=0);
 Bad:=OldPacket;RejectPacket;Check(USBEP0StatusOUT(Flow,Flow.Generation,0));
 Check(Flow.Phase=USB_EP0_COMPLETE);Check(USBEP0Valid(Flow));
 USBEP0Stall(Flow);Check(Flow.Phase=USB_EP0_STALLED);Check(USBEP0Valid(Flow));
 Check(not USBEP0NextIN(Flow,Packet));Check(not USBEP0AckIN(Flow,OldPacket));
 Check(USBEP0StartRead(Flow,1,1,8));Check(USBEP0NextIN(Flow,Packet));
 OldGeneration:=Flow.Generation;USBEP0Abort(Flow);
 Check(USBEP0Valid(Flow));Check(Flow.Phase=USB_EP0_IDLE);Check(Flow.Generation=OldGeneration+1);
 Check(not USBEP0AckIN(Flow,Packet));
 Flow.Generation:=$FFFFFFFF;Check(USBEP0StartRead(Flow,1,1,8));
 Check(Flow.Generation=1);Check(USBEP0NextIN(Flow,Packet));
 Bad:=Packet;Bad.Generation:=$FFFFFFFF;RejectPacket;
 Check(USBEP0AckIN(Flow,Packet));Check(USBEP0StatusOUT(Flow,1,0));
 for K:=0 to 10 do begin
   USBEP0Init(Flow);Check(USBEP0StartRead(Flow,65,64,8));
   case K of
    0:Flow.Generation:=0;1:Flow.MaxPacket:=7;2:Flow.Phase:=6;
    3:Flow.Pending:=2;4:Flow.NeedZLP:=2;5:Flow.NextPID:=2;
    6:Flow.Sent:=65;7:Flow.Total:=66;8:Flow.PendingLength:=9;
    9:Flow.NeedZLP:=0;10:Flow.Sent:=1;
   end;
   Saved:=Flow;Check(not USBEP0Valid(Flow));
   Check(not USBEP0NextIN(Flow,Packet));Check(SameFlow(Flow,Saved));
   Check(not USBEP0AckIN(Flow,Packet));Check(SameFlow(Flow,Saved));
   Check(not USBEP0StatusOUT(Flow,Flow.Generation,0));Check(SameFlow(Flow,Saved));
   Check(not USBEP0StartRead(Flow,1,1,8));Check(SameFlow(Flow,Saved));
   USBEP0Abort(Flow);Check(USBEP0Valid(Flow));
 end;
end;
'''

def prepare(index,rows):
    expected=[v for row in rows for v in reference(row)]+[0,0];count=len(expected)
    literals=','.join('$%X'%v for row in rows for v in (*row,len(packets(row))))
    name=f'USBEP0Probe{index:03d}'
    source=f'''program {name};
uses ArmUSBEP0;
const Inputs:array[{len(rows)*6}]of dword=({literals});
var Results:array[0..{count}]of dword;
 Flow,Saved:TUSBEP0Flow;Packet,Retry,Bad,OldPacket:TUSBEP0Packet;
 Errors,FirstError,Checks,Hash:dword;
 I,J,Base,Cursor,N,Req,M,Seed:word;Lost,Ok:boolean;
{HELPERS}
begin
 Cursor:=0;
 for I:=0 to {len(rows)-1} do begin
  Errors:=0;FirstError:=0;Checks:=0;Hash:=5381;Base:=I*6;
  Req:=word(Inputs[Base]);M:=word(Inputs[Base+2]);Lost:=Inputs[Base+3]<>0;
  Seed:=word(Inputs[Base+4]);N:=word(Inputs[Base+5]);
  USBEP0Init(Flow);Check(USBEP0StartRead(Flow,Req,Inputs[Base+1],M));
  Flow.Sent:=Seed;Flow.NextPID:=1 xor byte((Seed div M)and 1);
  Check(USBEP0Valid(Flow));
  for J:=0 to N-1 do begin
   Check(USBEP0NextIN(Flow,Packet));Saved:=Flow;
   Check(USBEP0NextIN(Flow,Retry));Check(SamePacket(Packet,Retry));Check(SameFlow(Flow,Saved));
   CheckBadTokens;
   if J<>0 then begin Bad:=OldPacket;RejectPacket;end;
   Saved:=Flow;
   Check(not USBEP0StatusOUT(Flow,Flow.Generation xor 1,0));Check(SameFlow(Flow,Saved));
   Check(not USBEP0StatusOUT(Flow,Flow.Generation,1));Check(SameFlow(Flow,Saved));
   Mix(Packet.Kind);Mix(Packet.PID);Mix(Packet.Offset);Mix(Packet.Count);Mix(Packet.Generation);
   Results[Cursor]:=Packet.Kind;inc(Cursor);Results[Cursor]:=Packet.PID;inc(Cursor);
   Results[Cursor]:=Packet.Offset;inc(Cursor);Results[Cursor]:=Packet.Count;inc(Cursor);
   Results[Cursor]:=Packet.Generation;inc(Cursor);
   if (J=N-1)and Lost and(Req<>0) then Check(USBEP0StatusOUT(Flow,Flow.Generation,0))
   else begin
    if (J<N-1)or(Req=0) then begin
     Saved:=Flow;Check(not USBEP0StatusOUT(Flow,Flow.Generation,0));Check(SameFlow(Flow,Saved));
    end;
    Check(USBEP0AckIN(Flow,Packet));
   end;
   Check(USBEP0Valid(Flow));OldPacket:=Packet;
   Saved:=Flow;Check(not USBEP0AckIN(Flow,Packet));Check(SameFlow(Flow,Saved));
  end;
  if Req<>0 then begin
   Check(USBEP0StatusOUT(Flow,Flow.Generation,0));Saved:=Flow;
   Check(USBEP0StatusOUT(Flow,Flow.Generation,0));Check(SameFlow(Flow,Saved));
  end else Check(not USBEP0StatusOUT(Flow,Flow.Generation,0));
  Saved:=Flow;Retry:=Packet;Check(not USBEP0NextIN(Flow,Packet));
  Check(SamePacket(Packet,Retry));Check(SameFlow(Flow,Saved));
  Results[Cursor]:=Errors;inc(Cursor);Results[Cursor]:=FirstError;inc(Cursor);
  Results[Cursor]:=Hash;inc(Cursor);Results[Cursor]:=N;inc(Cursor);
  Results[Cursor]:=Flow.Total;inc(Cursor);Results[Cursor]:=Flow.Phase;inc(Cursor);
  Results[Cursor]:=Flow.Sent;inc(Cursor);Results[Cursor]:=0;
  if USBEP0Valid(Flow) then Results[Cursor]:=1;inc(Cursor);
  Results[Cursor]:=Flow.Pending;inc(Cursor);Results[Cursor]:=Flow.NextPID;inc(Cursor);
  Results[Cursor]:=Flow.Generation;inc(Cursor);
 end;
 Errors:=0;FirstError:=0;Checks:=0;Lifecycle;
 Results[Cursor]:=Errors;inc(Cursor);Results[Cursor]:=FirstError;
 Results[{count}]:=${MARKER:X};while true do;
end.
'''
    path=WORK/'input'/f'batch-{index:03d}'/(name+'.mpas');path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(source.replace('\n','\r\n').encode('ascii'));return path,expected

def main():
    tracked=['tests/run_usb_ep0.py','tests/run_record_layout.py','apc.py','libraries/usb/ArmUSBEP0.mpas']
    tracked+=sorted(p.relative_to(ROOT).as_posix() for p in (ROOT/'compat').glob('*.py'))
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
      'scope':'Pure full-speed control-read/no-data packet scheduling, retries, token checks and completion. No MMIO, payload movement, control-write, CDC, USB timing or enumeration. Boundary cases seed Sent; they do not execute all preceding packets.',
      'sourceHashes':{p:sha(ROOT/p) for p in tracked},'fpcSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
      'emulator':engine_info(),'datasetSha256':digest(scenarios()),'scenarios':scenarios(),'images':[]}
    output=ROOT/'reports/usb-ep0-tests.json';groups=batches()
    try:
        prepared=[prepare(i,rows) for i,rows in enumerate(groups)]
        for name,target in TARGETS.items():
            for index,rows in enumerate(groups):
                source,expected=prepared[index]
                for profile in ('debug','release'):
                    out=WORK/name/f'batch-{index:03d}'/profile;built=apc.build(source,UNITS,out,profile,target=name)
                    actual,stats=layout.observe(out,source.stem,len(expected),MARKER,target)
                    assert actual==expected,(name,index,profile,[(i,a,b) for i,(a,b) in enumerate(zip(actual,expected)) if a!=b][:16])
                    report['images'].append({'target':name,'batch':index,'profile':profile,'imageSha256':built['sha256'],
                      'sourceSha256':sha(source),'caseDataSha256':digest(rows),'expectedSha256':digest(expected),
                      'cases':len(rows),'checkedValues':len(expected),'flashBytes':built['flashBytes'],
                      'staticRamBytes':built['staticRamBytes'],'execution':stats})
            print(name,len(groups),'batches pass Debug/Release',flush=True)
        report['summary']={'images':len(report['images']),'casesPerProfile':len(scenarios()),
          'executedCases':sum(r['cases'] for r in report['images']),'checkedValues':sum(r['checkedValues'] for r in report['images'])}
        report['status']='passed'
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:output.write_bytes((json.dumps(report,indent=2)+'\n').encode())
if __name__=='__main__':main()
