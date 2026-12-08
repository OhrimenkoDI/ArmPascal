"""Run CDC ACM control requests and cancellation cases on the ARM emulator."""

import json

import apc
from compat.targets import TARGETS
import run_dma_config as config
import run_record_layout as layout
from run_systick_legacy import sha


ROOT = apc.ROOT
WORK = ROOT/'build/usb-cdc-control'
NAME = 'USBCDCControlProbe'
MARKER = 0x600D92C1
UNITS = [ROOT/'libraries/usb'/f'{name}.mpas' for name in
         ('ArmUSBDeviceState','ArmUSBSetup','ArmUSBEP0','ArmUSBCDCControl')]
EXPECTED = [0,0xC2,1,0,0,0,8,0,0xE1,0,0,2,4,16,3,75,0]
PROGRAM = f'''program {NAME};
uses ArmUSBDeviceState, ArmUSBSetup, ArmUSBEP0, ArmUSBCDCControl;
var Control:TUSBCDCControl; Flow:TUSBEP0Flow; State:TUSBDeviceState;
    Setup:TUSBSetupPacket; Payload, Reply, Previous:TUSBCDCLineCoding;
    Packet, Status, Duplicate, Invalid:TUSBEP0Packet;
    Raw:array[8] of byte; Results:array[0..17] of dword;
    Sequence:dword; Errors, Cursor, Accepted, I, StopBits, Parity, Bits, Lines:word;
procedure Check(Value:boolean);
begin if not Value then Inc(Errors);end;
procedure Put(Value:dword);
begin Results[Cursor]:=Value;Inc(Cursor);end;
procedure FillReply;
var K:word;
begin for K:=0 to 6 do Reply[K]:=$A5;end;
procedure PacketSetup(Kind, RequestCode:byte; Value, Index, Count:word);
begin
  Raw[0]:=Kind;Raw[1]:=RequestCode;Raw[2]:=byte(Value and $FF);Raw[3]:=byte(Value shr 8);
  Raw[4]:=byte(Index and $FF);Raw[5]:=byte(Index shr 8);
  Raw[6]:=byte(Count and $FF);Raw[7]:=byte(Count shr 8);
  Check(USBDecodeSetup(@Raw[0],8,Setup));
end;
function BeginRequest:boolean;
begin Result:=USBCDCControlSetup(Control,Flow,State,Setup,0,64);end;
procedure MakeOUT;
begin
  Packet.Kind:=USB_EP0_PACKET_OUT;Packet.Generation:=Flow.Generation;
  Packet.Offset:=0;Packet.Count:=7;Packet.PID:=1;
end;
function SameCoding(var A,B:TUSBCDCLineCoding):boolean;
var K:word;
begin Result:=false;for K:=0 to 6 do if A[K]<>B[K] then exit;Result:=true;end;
procedure ExpectedStatus;
var K:word;
begin
  FillReply;
  Check(USBCDCControlNextIN(Control,Flow,Reply,Status));
  Check((Status.Kind=USB_EP0_PACKET_STATUS)and(Status.PID=1)and(Status.Count=0));
  for K:=0 to 6 do Check(Reply[K]=$A5);
  Invalid:=Status;Invalid.Generation:=Invalid.Generation xor 1;
  Check(not USBCDCControlAckIN(Control,Flow,Invalid));
end;
procedure ReadCoding;
begin
  PacketSetup($A1,$21,0,0,7);Check(BeginRequest);
  Check(USBCDCControlNextIN(Control,Flow,Reply,Status));
  Check((Status.Kind=USB_EP0_PACKET_DATA)and(Status.Count=7)and(Status.PID=1));
  Check(SameCoding(Reply,Control.LineCoding));
  Check(not USBCDCControlStatusOUT(Control,Flow,Status.Generation xor 1,0));
  Check(USBCDCControlAckIN(Control,Flow,Status));
  Check(USBCDCControlStatusOUT(Control,Flow,Status.Generation,0));
  Check(USBCDCControlStatusOUT(Control,Flow,Status.Generation,0));
end;
procedure BadSetup(Kind,RequestCode:byte;Value,Index,Count:word);
begin
  PacketSetup(Kind,RequestCode,Value,Index,Count);Sequence:=Flow.Generation;
  Check(not BeginRequest);Check((Flow.Phase=USB_EP0_STALLED)and(Flow.Generation<>Sequence));
  Check(not USBCDCControlNextIN(Control,Flow,Reply,Status));
end;
procedure InvalidCoding;
begin
  PacketSetup($21,$20,0,0,7);Check(BeginRequest);MakeOUT;
  Check(not USBCDCControlReceive(Control,Flow,Packet,Payload));
  Check(Flow.Phase=USB_EP0_STALLED);Check(SameCoding(Previous,Control.LineCoding));
  Check(not USBCDCControlNextIN(Control,Flow,Reply,Status));
end;
begin
  USBStateReset(State);USBEP0Init(Flow);USBCDCControlReset(Control);
  BadSetup($A1,$21,0,0,7);
  Check(USBStateConfirmAddress(State,6));Check(USBStateConfirmConfiguration(State,1,true));
  BadSetup($21,$21,0,0,7);BadSetup($A1,$20,0,0,7);BadSetup($20,$20,0,0,7);
  BadSetup($21,$20,1,0,7);BadSetup($21,$20,0,1,7);BadSetup($21,$20,0,$100,7);
  BadSetup($21,$20,0,0,6);BadSetup($21,$20,0,0,8);BadSetup($A1,$21,0,0,0);
  BadSetup($A1,$21,0,0,8);BadSetup($A1,$21,1,0,7);BadSetup($21,$22,4,0,0);
  BadSetup($21,$22,0,0,1);BadSetup($A1,$22,0,0,0);BadSetup($21,$23,0,0,0);
  ReadCoding;for I:=0 to 6 do Put(Reply[I]);

  Previous:=Control.LineCoding;
  Payload:=Previous;Payload[1]:=$E1;Payload[2]:=0;Payload[4]:=2;Payload[5]:=4;Payload[6]:=16;
  PacketSetup($21,$20,0,0,7);Check(BeginRequest);MakeOUT;
  Check(not USBCDCControlNextIN(Control,Flow,Reply,Status));
  Invalid:=Packet;Invalid.Count:=6;
  Check(not USBCDCControlReceive(Control,Flow,Invalid,Payload));
  Check(USBCDCControlReceive(Control,Flow,Packet,Payload));
  Check(SameCoding(Previous,Control.LineCoding));
  Duplicate:=Packet;Payload[1]:=$FF;
  Check(USBCDCControlReceive(Control,Flow,Duplicate,Payload));
  ExpectedStatus;Check(SameCoding(Previous,Control.LineCoding));
  Check(USBCDCControlAckIN(Control,Flow,Status));
  Check(not USBCDCControlAckIN(Control,Flow,Status));
  Check(not USBCDCControlReceive(Control,Flow,Duplicate,Payload));
  ReadCoding;for I:=0 to 6 do Put(Reply[I]);
  Previous:=Control.LineCoding;
  Payload:=Previous;Payload[4]:=3;InvalidCoding;
  Payload:=Previous;Payload[5]:=5;InvalidCoding;
  Payload:=Previous;Payload[6]:=9;InvalidCoding;

  PacketSetup($21,$22,3,0,0);Check(BeginRequest);ExpectedStatus;
  Check(Control.LineState=0);
  PacketSetup($A1,$21,0,0,7);Check(BeginRequest);
  Check(not USBCDCControlAckIN(Control,Flow,Status));Check(Control.LineState=0);
  for Lines:=0 to 3 do begin
    Sequence:=Control.LineState;
    PacketSetup($21,$22,Lines,0,0);Check(BeginRequest);ExpectedStatus;
    Check(Control.LineState=Sequence);Check(USBCDCControlAckIN(Control,Flow,Status));
    Check(Control.LineState=Lines);Check(not USBCDCControlAckIN(Control,Flow,Status));
  end;
  Put(Control.LineState);

  for StopBits:=0 to 2 do for Parity:=0 to 4 do for Bits:=5 to 9 do begin
    Payload:=Control.LineCoding;Payload[4]:=byte(StopBits);Payload[5]:=byte(Parity);Payload[6]:=byte(Bits);
    if Bits=9 then Payload[6]:=16;
    PacketSetup($21,$20,0,0,7);Check(BeginRequest);MakeOUT;
    Check(USBCDCControlReceive(Control,Flow,Packet,Payload));ExpectedStatus;
    Check(USBCDCControlAckIN(Control,Flow,Status));Check(SameCoding(Payload,Control.LineCoding));
    Inc(Accepted);
  end;
  Put(Accepted);

  PacketSetup($21,$20,0,0,7);Check(BeginRequest);MakeOUT;
  Check(USBCDCControlReceive(Control,Flow,Packet,Payload));ExpectedStatus;
  USBEP0Abort(Flow);USBCDCControlReset(Control);
  Check(not USBCDCControlAckIN(Control,Flow,Status));Check(Control.LineState=0);
  Check((Control.LineCoding[1]=$C2)and(Control.LineCoding[2]=1)and(Control.LineCoding[6]=8));
  Put(Errors);Results[17]:=${MARKER:X};while true do;
end.
'''


def main():
    source = config.write(WORK/'inputs'/(NAME+'.mpas'),PROGRAM)
    images = []
    for target in TARGETS.values():
        for profile in ('release','debug'):
            out = WORK/target.name/profile
            build = apc.build(source,UNITS,out,profile,target=target.name)
            actual,_ = layout.observe(out,NAME,len(EXPECTED),MARKER,target)
            assert actual == EXPECTED, (target.name,profile,actual,EXPECTED)
            images.append({'target':target.name,'profile':profile,'imageSha256':build['sha256'],
                           'valuesChecked':len(actual),'codingCombinations':actual[15]})
    report = {'status':'passed', 'hardwareAccessed':False, 'images':images, 'expected':EXPECTED,
              'sourceHashes':{str(p.relative_to(ROOT)):sha(p) for p in [source,*UNITS]}}
    (ROOT/'reports/usb-cdc-control.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
    print(len(images),'ARM images passed CDC control requests and cancellation',flush=True)


if __name__ == '__main__':
    main()
