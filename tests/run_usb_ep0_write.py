"""Exercise full-speed EP0 OUT packet ordering and deferred status on ARM."""

import argparse
import json
from unittest.mock import patch

import apc
from compat.targets import TARGETS
import run_dma_config as config
import run_record_layout as layout
import run_usb_descriptor_transfer as descriptor_suite
import run_usb_ep0 as read_suite
import run_usb_standard_control as standard_suite
from run_systick_legacy import sha


ROOT = apc.ROOT
WORK = ROOT/'build/usb-ep0-write'
NAME = 'USBEP0Write'
MARKER = 0x600D92C0
CASES = [(size,requested,0) for size in (8,16,32,64)
         for requested in (1,7,size,size+1,2*size,2*size+1)]
CASES += [(size,65535,(65535//size-1)*size) for size in (8,16,32,64)]


def reference():
    words = []
    for size, requested, start in CASES:
        packets = len(range(start, requested, size))
        words.extend((requested, packets, 1, 0, requested, 4))
    return [*words,0]


def input_source():
    inputs = ','.join(str(value) for case in CASES for value in case)
    count = len(reference())
    # Reuse the read suite's state comparison, including the direction flag.
    compare_flow = read_suite.HELPERS.split('function SameFlow',1)[1].split('function SamePacket',1)[0]
    return config.write(WORK/'inputs'/(NAME+'.mpas'), f'''program {NAME};
uses ArmUSBEP0;
const Inputs : array[{len(CASES)*3}] of word = ({inputs});
var Results : array[0..{count}] of dword;
    Flow, Saved : TUSBEP0Flow;
    Packet, Bad, Status : TUSBEP0Packet;
    M, Requested, Offset, N, Seen, I, Cursor, Errors : word;
    Retry : boolean;
procedure Check(Value:boolean);
begin if not Value then inc(Errors);end;
function SameFlow{compare_flow}
procedure Reject(P:TUSBEP0Packet);
begin Saved:=Flow;Retry:=true;Check(not USBEP0AcceptOUT(Flow,P,Retry));
  Check(SameFlow(Flow,Saved));Check(Retry);end;
procedure Start(RequestedBytes, PacketSize:word);
begin USBEP0Init(Flow);Check(USBEP0StartWrite(Flow,RequestedBytes,PacketSize));
  Check(USBEP0Valid(Flow));Check(not USBEP0NextIN(Flow,Status));end;
procedure Lifecycle;
var Gen : dword;
begin
  Start(7,64);Packet.Generation:=Flow.Generation;Packet.Kind:=USB_EP0_PACKET_OUT;
  Packet.Offset:=0;Packet.Count:=7;Packet.PID:=1;
  Saved:=Flow;Check(not USBEP0StartWrite(Flow,0,64));Check(SameFlow(Flow,Saved));
  Check(not USBEP0StartWrite(Flow,7,9));Check(SameFlow(Flow,Saved));
  Check(not USBEP0CompleteWrite(Flow,Flow.Generation,true));Check(SameFlow(Flow,Saved));
  Check(USBEP0AcceptOUT(Flow,Packet,Retry));Check(not Retry);
  Gen:=Flow.Generation;
  Check(not USBEP0CompleteWrite(Flow,Gen,false));Check(Flow.Phase=USB_EP0_STALLED);
  Check(Flow.Generation<>Gen);Check(USBEP0Valid(Flow));Reject(Packet);
  Check(USBEP0StartWrite(Flow,7,64));Reject(Packet);
  Packet.Generation:=Flow.Generation;Check(USBEP0AcceptOUT(Flow,Packet,Retry));
  Check(USBEP0StartRead(Flow,7,7,64));Reject(Packet);
  Check(USBEP0NextIN(Flow,Status));Check(Status.Kind=USB_EP0_PACKET_DATA);
  USBEP0Abort(Flow);Check(USBEP0Valid(Flow));Check(Flow.WriteRequest=0);Reject(Packet);
  Start(7,64);Flow.WriteRequest:=2;Check(not USBEP0Valid(Flow));
  Start(7,64);Flow.Pending:=1;Check(not USBEP0Valid(Flow));
  Start(7,64);Flow.Phase:=USB_EP0_WRITE_PENDING;Check(not USBEP0Valid(Flow));
end;
begin
  Cursor:=0;
  for I:=0 to {len(CASES)-1} do begin
    M:=Inputs[3*I];Requested:=Inputs[3*I+1];Offset:=Inputs[3*I+2];Seen:=0;
    Start(Requested,M);Flow.Sent:=Offset;Flow.NextPID:=1 xor byte((Offset div M) and 1);
    while Offset<Requested do begin
      N:=Requested-Offset;if N>M then N:=M;
      Packet.Kind:=USB_EP0_PACKET_OUT;Packet.Generation:=Flow.Generation;
      Packet.Offset:=Offset;Packet.Count:=N;Packet.PID:=1 xor byte((Offset div M) and 1);
      Bad:=Packet;Bad.Generation:=Bad.Generation xor 1;Reject(Bad);
      Bad:=Packet;Bad.Kind:=USB_EP0_PACKET_DATA;Reject(Bad);
      Bad:=Packet;Bad.Offset:=Bad.Offset+1;Reject(Bad);
      Bad:=Packet;Bad.Count:=Bad.Count-1;Reject(Bad);
      Bad:=Packet;Bad.Count:=Bad.Count+1;Reject(Bad);
      Bad:=Packet;Bad.PID:=Bad.PID xor 1;Reject(Bad);
      Check(USBEP0AcceptOUT(Flow,Packet,Retry));Check(not Retry);
      Offset:=Offset+N;Inc(Seen);Check(Flow.Sent=Offset);Check(USBEP0Valid(Flow));
      Saved:=Flow;Check(USBEP0AcceptOUT(Flow,Packet,Retry));Check(Retry);Check(SameFlow(Flow,Saved));
      Check(not USBEP0NextIN(Flow,Status));
    end;
    Check(Flow.Phase=USB_EP0_WRITE_PENDING);
    Saved:=Flow;Check(not USBEP0CompleteWrite(Flow,Flow.Generation xor 1,true));
    Check(SameFlow(Flow,Saved));
    Check(USBEP0CompleteWrite(Flow,Flow.Generation,true));
    Check(USBEP0NextIN(Flow,Status));Check(Status.Kind=USB_EP0_PACKET_STATUS);
    Check(Status.Generation=Packet.Generation);
    Saved:=Flow;Check(USBEP0AcceptOUT(Flow,Packet,Retry));Check(Retry);Check(SameFlow(Flow,Saved));
    Check(not USBEP0StatusOUT(Flow,Flow.Generation,0));
    Results[Cursor]:=Flow.Sent;Inc(Cursor);Results[Cursor]:=Seen;Inc(Cursor);
    Results[Cursor]:=Status.PID;Inc(Cursor);Results[Cursor]:=Status.Count;Inc(Cursor);
    Results[Cursor]:=Status.Offset;Inc(Cursor);
    Check(USBEP0AckIN(Flow,Status));Check(USBEP0Valid(Flow));
    Check(not USBEP0AckIN(Flow,Status));Check(not USBEP0StatusOUT(Flow,Flow.Generation,0));
    Reject(Packet);Results[Cursor]:=Flow.Phase;Inc(Cursor);
  end;
  Lifecycle;
  Results[Cursor]:=Errors;
  Results[{count}]:=${MARKER:X};while true do;
end.
''')


def previous_paths():
    results = {}
    for label, suite in (('controlRead',read_suite), ('descriptorRead',descriptor_suite),
                         ('standardControl',standard_suite)):
        images = checked = 0
        folder = WORK/'regression'/label
        if label != 'controlRead':
            original = suite.descriptors.SERVO
            assert sha(original) == suite.descriptors.LEGACY[original]
        with patch.object(suite,'WORK',folder):
            for index, rows in enumerate(suite.batches()):
                source,expected = suite.prepare(index,rows)
                for target in TARGETS.values():
                    for profile in ('release','debug'):
                        out = folder/target.name/profile/source.stem
                        apc.build(source,suite.UNITS,out,profile,target=target.name)
                        if label == 'descriptorRead':
                            values,_ = suite.observe(out,source.stem,len(expected),target)
                        else:
                            values,_ = layout.observe(out,source.stem,len(expected),suite.MARKER,target)
                        assert values == expected, (label,target.name,profile,index)
                        images += 1
                        checked += len(values)
        results[label] = {'images':images, 'valuesChecked':checked}
        print(label,images,'ARM images passed',flush=True)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--regress-read',action='store_true',help='Also rerun the previous IN/standard protocol matrices')
    args = parser.parse_args()
    source = input_source()
    expected = reference()
    images = []
    for target in TARGETS.values():
        for profile in ('release','debug'):
            out = WORK/target.name/profile
            build = apc.build(source,read_suite.UNITS,out,profile,target=target.name)
            values, _ = layout.observe(out,NAME,len(expected),MARKER,target)
            assert values == expected, (target.name,profile,values)
            images.append({'target':target.name,'profile':profile,'cases':len(CASES),
                           'valuesChecked':len(values),'imageSha256':build['sha256']})
    report = {'status':'passed','hardwareAccessed':False,'images':images,'inputsSha256':sha(source),
              'ep0Sha256':sha(read_suite.UNITS[0])}
    if args.regress_read:
        report['regression'] = previous_paths()
    (ROOT/'reports/usb-ep0-write.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
    print(len(images),'ARM images passed control-write cases and lifecycle checks')


if __name__ == '__main__':
    main()
