"""ARP and IPv4 echo for the dedicated F767 bench without a Windows IP alias."""

from contextlib import contextmanager
import ctypes
import os
from pathlib import Path
import secrets
import struct
import time
import uuid

from run_goz_f767_flash_bench import powershell_json, utc


ETH_ARP=0x0806
ETH_IP=0x0800
ARP_LAYOUT=struct.Struct('!HHBBH6s4s6s4s')
IP_LAYOUT=struct.Struct('!BBHHHBBH4s4s')
ECHO_LAYOUT=struct.Struct('!BBHHH')
PAYLOAD=b'ARM Pascal F767 bench'.ljust(32,b'!')


class PacketHeader(ctypes.Structure):
    _fields_=[('seconds',ctypes.c_long),('microseconds',ctypes.c_long),
              ('captured',ctypes.c_uint32),('length',ctypes.c_uint32)]


def checksum(data):
    data=data.ljust(len(data)+(len(data)&1),b'\0')
    total=sum(struct.unpack(f'!{len(data)//2}H',data))
    while total>>16:
        total=(total & 0xFFFF)+(total>>16)
    return (~total)&0xFFFF


def arp_request(mac, local, endpoint):
    frame=struct.pack('!6s6sH',b'\xff'*6,mac,ETH_ARP)
    return (frame+ARP_LAYOUT.pack(1,ETH_IP,6,4,1,mac,local,b'\0'*6,endpoint)).ljust(60,b'\0')


def arp_matches(frame, mac, local, endpoint, expected):
    return (len(frame)>=14+ARP_LAYOUT.size and
            struct.unpack_from('!6s6sH',frame)==(mac,expected,ETH_ARP) and
            ARP_LAYOUT.unpack_from(frame,14)==(1,ETH_IP,6,4,2,expected,endpoint,mac,local))


def echo_request(mac, destination, local, endpoint, identifier, sequence):
    data=ECHO_LAYOUT.pack(8,0,0,identifier,sequence)+PAYLOAD
    data=ECHO_LAYOUT.pack(8,0,checksum(data),identifier,sequence)+PAYLOAD
    header=IP_LAYOUT.pack(0x45,0,20+len(data),identifier,0,64,1,0,local,endpoint)
    header=header[:10]+struct.pack('!H',checksum(header))+header[12:]
    return struct.pack('!6s6sH',destination,mac,ETH_IP)+header+data


def echo_matches(frame, mac, expected, local, endpoint, identifier, sequence):
    if len(frame)<14+IP_LAYOUT.size+ECHO_LAYOUT.size+len(PAYLOAD):
        return False
    if struct.unpack_from('!6s6sH',frame)!=(mac,expected,ETH_IP):
        return False
    version,_,length,_,fragments,_,protocol,_,source,destination=IP_LAYOUT.unpack_from(frame,14)
    if (version!=0x45 or fragments & 0x3FFF or protocol!=1 or source!=endpoint or destination!=local
            or length!=20+ECHO_LAYOUT.size+len(PAYLOAD) or checksum(frame[14:34])):
        return False
    echo=frame[34:14+length]
    kind,code,_,reply_identifier,reply_sequence=ECHO_LAYOUT.unpack_from(echo)
    return (kind,code,reply_identifier,reply_sequence)==(0,0,identifier,sequence) and (
            echo[ECHO_LAYOUT.size:]==PAYLOAD and checksum(echo)==0)


@contextmanager
def ethernet_capture(adapter_guid):
    directory=Path(os.environ['SystemRoot'])/'System32/Npcap'
    identifier=uuid.UUID(adapter_guid.strip('{}'))
    with os.add_dll_directory(str(directory)):
        library=ctypes.CDLL(str(directory/'wpcap.dll'))
        library.pcap_open_live.argtypes=[ctypes.c_char_p,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_char_p]
        library.pcap_open_live.restype=ctypes.c_void_p
        library.pcap_close.argtypes=[ctypes.c_void_p]
        library.pcap_setnonblock.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_char_p]
        library.pcap_datalink.argtypes=[ctypes.c_void_p]
        library.pcap_next_ex.argtypes=[ctypes.c_void_p,ctypes.POINTER(ctypes.POINTER(PacketHeader)),
                                      ctypes.POINTER(ctypes.POINTER(ctypes.c_ubyte))]
        library.pcap_sendpacket.argtypes=[ctypes.c_void_p,ctypes.c_char_p,ctypes.c_int]
        error=ctypes.create_string_buffer(256)
        device=rf'\Device\NPF_{{{identifier}}}'.encode('ascii')
        handle=library.pcap_open_live(device,1514,0,50,error)
        if not handle:
            raise OSError(error.value.decode(errors='replace'))
        try:
            if library.pcap_datalink(handle)!=1 or library.pcap_setnonblock(handle,1,error)!=0:
                raise OSError('Npcap could not prepare nonblocking Ethernet: '+error.value.decode(errors='replace'))
            yield library,handle
        finally:
            library.pcap_close(handle)


def interface_descriptor(folder, interface):
    index=int(interface['InterfaceIndex'])
    rows=powershell_json(folder,'npcap-interface',
        f'ConvertTo-Json -Compress -InputObject @(Get-NetAdapter -InterfaceIndex {index} | '
        'Select-Object InterfaceIndex,Name,MacAddress,'
        "@{Name='InterfaceGuid';Expression={[string]$_.InterfaceGuid}}, "
        "@{Name='Status';Expression={[string]$_.Status}})" )
    if len(rows)!=1 or str(rows[0]['Status']).lower()!='up' or int(rows[0]['InterfaceIndex'])!=index:
        raise RuntimeError('The selected Nucleo Ethernet adapter is unavailable')
    row,=rows
    uuid.UUID(row['InterfaceGuid'].strip('{}'))
    if len(bytes.fromhex(row['MacAddress'].replace('-','')))!=6:
        raise RuntimeError('Invalid Ethernet adapter MAC')
    return row


def exchange(capture, sent, accepts, timeout=1.5):
    library,handle=capture
    if library.pcap_sendpacket(handle,sent,len(sent))!=0:
        raise OSError('Npcap failed to send the bench frame')
    deadline=time.monotonic()+timeout
    header=ctypes.POINTER(PacketHeader)()
    data=ctypes.POINTER(ctypes.c_ubyte)()
    while time.monotonic()<deadline:
        result=library.pcap_next_ex(handle,ctypes.byref(header),ctypes.byref(data))
        if result<0:
            raise OSError('Npcap failed to capture the bench reply')
        if result==0:
            time.sleep(0.01)
            continue
        frame=ctypes.string_at(data,header.contents.captured)
        if accepts(frame):
            return frame
    return None


def observe(folder, adapter, endpoint, local, expected_mac, count=3):
    mac=bytes.fromhex(adapter['MacAddress'].replace('-',''))
    expected=bytes.fromhex(expected_mac.replace('-',''))
    local_bytes,endpoint_bytes=local.packed,endpoint.packed
    report={'method':'Npcap Ethernet ARP and ICMP','interfaceIndex':adapter['InterfaceIndex'],
            'localIPv4':str(local),'targetIPv4':str(endpoint),'expectedMac':expected_mac,'pings':[]}
    arp=arp_request(mac,local_bytes,endpoint_bytes)
    (folder/'candidate-arp-request.bin').write_bytes(arp)
    identifier=secrets.randbits(16)
    with ethernet_capture(adapter['InterfaceGuid']) as capture:
        answer=exchange(capture,arp,lambda frame:arp_matches(frame,mac,local_bytes,endpoint_bytes,expected))
        report['arpReplyMatched']=answer is not None
        if answer:
            (folder/'candidate-arp-reply.bin').write_bytes(answer)
            for sequence in range(1,count+1):
                sent=echo_request(mac,expected,local_bytes,endpoint_bytes,identifier,sequence)
                started=time.monotonic()
                sent_at=utc()
                answer=exchange(capture,sent,lambda frame:echo_matches(
                    frame,mac,expected,local_bytes,endpoint_bytes,identifier,sequence))
                result={'sequence':sequence,'sentUtc':sent_at,'receivedUtc':utc() if answer else None,
                        'matched':answer is not None}
                if answer:
                    result['rttMs']=round((time.monotonic()-started)*1000,2)
                    (folder/f'candidate-echo-reply-{sequence}.bin').write_bytes(answer)
                report['pings'].append(result)
    report['matchingIcmpReplies']=sum(reply['matched'] for reply in report['pings'])
    report['status']='passed' if report['arpReplyMatched'] and report['matchingIcmpReplies']==count else 'failed'
    return report
