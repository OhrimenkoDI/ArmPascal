"""Exercise standard and CDC ACM requests interleaved on one EP0."""

import json

import apc
from compat.targets import TARGETS
import run_dma_config as config
import run_record_layout as layout
import run_usb_descriptors as descriptors
from run_systick_legacy import sha


ROOT = apc.ROOT
WORK = ROOT/'build/usb-acm-device'
NAME = 'USBACMDeviceProbe'
MARKER = 0x600D92C2
UNITS = [descriptors.SERVO,*[ROOT/'libraries/usb'/f'{name}.mpas' for name in (
    'ArmUSBDeviceState','ArmUSBSetup','ArmUSBDescriptors','ArmUSBEP0','ArmUSBDescriptorTransfer',
    'ArmUSBStandardControl','ArmUSBCDCControl','ArmUSBACMDevice')]]
EXPECTED = [0xBC,0x2D,2,4,0,0xE1,0,0,0,0,8,3,1,0,0]
PROGRAM = f'''program {NAME};
uses USBdsc, ArmUSBEP0, ArmUSBDescriptors, ArmUSBACMDevice;
var Device:TUSBACMDevice; Catalog:TUSBDescriptorCatalog;
    Reply:array[66] of byte; Raw:array[8] of byte;
    OutToken, InToken, Obsolete:TUSBEP0Packet;
    Address:dword; Index, Cursor, Errors:word;
    Results:array[0..15] of dword;
procedure Check(Value:boolean);
begin if not Value then Inc(Errors);end;
procedure Put(Value:dword);
begin Results[Cursor]:=Value;Inc(Cursor);end;
function Request(Kind,Req:byte; Value, Count:word):boolean;
begin
  Raw[0]:=Kind;Raw[1]:=Req;Raw[2]:=byte(Value and $FF);Raw[3]:=byte(Value shr 8);
  Raw[4]:=0;Raw[5]:=0;Raw[6]:=byte(Count and $FF);Raw[7]:=byte(Count shr 8);
  Result:=USBACMSetup(Device,Catalog,@Raw[0],8,64,0,0);
end;
function Generation:dword;
begin Result:=Device.Standard.Transfer.Flow.Generation;end;
procedure Configuration(Value:word);
begin
  Check(Request(0,9,Value,0));Check(not USBACMNextIN(Device,nil,0,InToken));
  Check(not USBACMCompleteConfiguration(Device,Generation xor 1,true));
  Check(USBACMCompleteConfiguration(Device,Generation,true));
  Check(USBACMNextIN(Device,nil,0,InToken));Check(InToken.Kind=USB_EP0_PACKET_STATUS);
  Check(USBACMAckIN(Device,InToken));
end;
procedure MakeOUT;
begin
  OutToken.Kind:=USB_EP0_PACKET_OUT;OutToken.PID:=1;
  OutToken.Offset:=0;OutToken.Count:=7;OutToken.Generation:=Generation;
end;
begin
  USBACMInit(Device);
  Catalog.Device.Address:=dword(@device_dsc);Catalog.Device.Capacity:=SizeOf(device_dsc);
  Catalog.Configuration.Address:=dword(@configDescriptor1);Catalog.Configuration.Capacity:=SizeOf(configDescriptor1);
  Catalog.TextLanguage:=$409;
  Check(Request($80,6,$0100,18));
  Check(USBACMNextIN(Device,@Reply[1],64,InToken));Check(InToken.Count=18);
  for Index:=9 to 12 do Put(Reply[Index]);
  Check(USBACMAckIN(Device,InToken));Check(USBACMStatusOUT(Device,Generation,0));

  Check(Request(0,5,6,0));Check(USBACMNextIN(Device,nil,0,InToken));
  Obsolete:=InToken;Check(Device.Standard.State.DeviceAddress=0);
  Check(USBACMAckIN(Device,InToken));Check(Device.Standard.State.DeviceAddress=6);
  Check(not Request($A1,$21,0,7));Check(Device.Standard.Transfer.Flow.Phase=USB_EP0_STALLED);
  Configuration(1);
  Check(not USBACMAckIN(Device,Obsolete));Check(Device.Standard.State.Configuration=1);

  Check(Request($21,$22,3,0));Check(USBACMNextIN(Device,nil,0,InToken));
  Obsolete:=InToken;Address:=Generation;
  Check(not USBACMSetup(Device,Catalog,@Raw[0],7,64,0,0));Check(Generation=Address);
  Check(not USBACMSetup(Device,Catalog,@Device.CDC.LineCoding[0],8,64,0,0));Check(Generation=Address);
  Check(Request($80,8,0,1));Check(not USBACMAckIN(Device,Obsolete));Check(Device.CDC.LineState=0);
  Check(USBACMNextIN(Device,@Reply[1],1,InToken));Check(Reply[1]=1);
  Check(USBACMAckIN(Device,InToken));Check(USBACMStatusOUT(Device,Generation,0));

  Check(Request($21,$20,0,7));MakeOUT;
  Reply[0]:=0;Reply[1]:=$E1;Reply[2]:=0;Reply[3]:=0;Reply[4]:=0;Reply[5]:=0;Reply[6]:=8;
  Check(not USBACMReceiveOUT(Device,OutToken,@Reply[0],6));
  Check(not USBACMReceiveOUT(Device,OutToken,nil,7));
  Check(USBACMReceiveOUT(Device,OutToken,@Reply[0],7));
  Check(USBACMReceiveOUT(Device,OutToken,nil,0));
  Check(Device.CDC.LineCoding[1]=$C2);Check(USBACMNextIN(Device,nil,0,InToken));
  Check(USBACMAckIN(Device,InToken));Check(Device.CDC.LineCoding[1]=$E1);
  Check(not USBACMReceiveOUT(Device,OutToken,nil,0));
  Check(Request($A1,$21,0,7));
  Check(not USBACMNextIN(Device,@Reply[1],6,InToken));
  Check(not USBACMNextIN(Device,@Device.CDC.LineCoding[0],7,InToken));
  Check(Device.Standard.Transfer.Flow.Pending=0);
  Reply[0]:=$A5;Reply[8]:=$5A;
  Check(USBACMNextIN(Device,@Reply[1],7,InToken));
  Check((InToken.Count=7)and(Reply[0]=$A5)and(Reply[8]=$5A));
  for Index:=1 to 7 do Put(Reply[Index]);
  Check(USBACMAckIN(Device,InToken));Check(USBACMStatusOUT(Device,Generation,0));
  Check(Request($21,$22,3,0));Check(USBACMNextIN(Device,nil,0,InToken));
  Check(USBACMAckIN(Device,InToken));Put(Device.CDC.LineState);Put(Device.Standard.State.Configuration);
  Configuration(0);Put(Device.CDC.LineState);Check(Device.CDC.LineCoding[1]=$C2);
  USBACMReset(Device);Check(Device.Standard.State.DeviceAddress=0);
  Check(not USBACMAckIN(Device,InToken));Put(Errors);
  Results[15]:=${MARKER:X};while true do;
end.
'''


def main():
    assert sha(descriptors.SERVO) == descriptors.LEGACY[descriptors.SERVO]
    source = config.write(WORK/'inputs'/(NAME+'.mpas'),PROGRAM)
    images = []
    for target in TARGETS.values():
        for profile in ('release','debug'):
            out = WORK/target.name/profile
            build = apc.build(source,UNITS,out,profile,target=target.name)
            actual,_ = layout.observe(out,NAME,len(EXPECTED),MARKER,target)
            assert actual == EXPECTED, (target.name,profile,actual,EXPECTED)
            images.append({'target':target.name,'profile':profile,'imageSha256':build['sha256'],
                           'valuesChecked':len(actual)})
    report = {'status':'passed','hardwareAccessed':False,'images':images,'expected':EXPECTED,
              'sourceHashes':{p.relative_to(ROOT).as_posix():sha(p) for p in (source,*UNITS)}}
    (ROOT/'reports/usb-acm-device.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
    print(len(images),'ARM images passed interleaved standard and CDC ACM requests')


if __name__ == '__main__':
    main()
