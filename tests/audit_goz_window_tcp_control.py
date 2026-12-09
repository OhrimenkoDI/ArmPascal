"""Capture generated TCP ACK/FIN frames offline from the pinned GOZ-Window BINs."""

import argparse
import json
from pathlib import Path
import random
import re
import struct

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP

from audit_goz_f767_uart2_rx_dma import BIN_SHA256, LISTING, REFERENCE, ROOT
from audit_goz_window_clock import LISTING_SHA256, PROJECT
from compat.corpus import sha, verify_snapshot
from run_f767_goz_uart import EXIT, SP, build_machine, read_symbols


WORK = ROOT/'build/f767-window-tcp-control'
REFERENCE_ARM = ROOT/'build/f767-window-fpc-flags/O2-Os'
ARM_SHA = 'd3b22f8f8d66f3ff9b9371150892254c45da6e97b50b5402ae62b898090ea5f5'
DRIVER = PROJECT/'Ethernet/Drv_Ethernet.mpas'
SOURCE_SHA = 'b970e9371e4f1deddb83876e46bde060b4b0d2a5f7d24b90792e5426cd456047'
RECORD = 0x20070000
RECORD_SIZE = 44
IDENTIFIER = 16
CONTROL = {'ack':(0x10,0x1000),'fin':(0x11,0x16D0)}


def records():
    rng = random.Random(0xF767)
    cases = []
    for i,ident in enumerate((0,1,0xFFFE,0xFFFF,*[rng.randrange(65536) for _ in range(28)])):
        fields = bytearray(rng.getrandbits(8) for _ in range(RECORD_SIZE))
        seq,ack = ((0,0),(0xFFFFFFFF,0),(0,0xFFFFFFFF),(0xFFFFFFFF,0xFFFFFFFF))[i%4] if i<4 else (
            rng.getrandbits(32),rng.getrandbits(32))
        struct.pack_into('<IIH',fields,8,seq,ack,ident)
        fields[18:24] = bytes((0x02,0x10,0x00,0x52,0x30,i))
        fields[24:28] = bytes((192,0,2,1+i))
        fields[30:36] = bytes((0x02,0x11,0x01,0x60,0x00,255-i))
        fields[36:40] = bytes((198,51,100,64+i))
        struct.pack_into('<H',fields,28,(80,443,1024,65535)[i%4])
        struct.pack_into('<H',fields,40,1200+i)
        cases.append(bytes(fields))
    return cases


def checksum(data):
    if len(data)%2:
        data += b'\x00'
    total = sum(struct.unpack('>'+str(len(data)//2)+'H',data))
    while total>>16:
        total = (total & 0xFFFF)+(total>>16)
    return (~total)&0xFFFF


def model(connection, mode):
    flags, window = CONTROL[mode]
    seq,ack,ident = struct.unpack_from('<IIH',connection,8)
    local,remote = connection[36:40],connection[24:28]
    source_port = struct.unpack_from('<H',connection,40)[0]
    destination_port = struct.unpack_from('<H',connection,28)[0]
    new_id = (ident+1)&0xFFFF
    eth = connection[18:24]+connection[30:36]+b'\x08\x00'
    ipv4 = bytearray(struct.pack('>BBHHHBBH4s4s',0x45,0,40,new_id,0x4000,128,6,0,local,remote))
    tcp = bytearray(struct.pack('>HHIIBBHHH',source_port,destination_port,seq,ack,0x50,flags,window,0,0))
    pseudo = struct.pack('>4s4sBBH',local,remote,0,6,len(tcp))
    struct.pack_into('>H',ipv4,10,checksum(ipv4))
    struct.pack_into('>H',tcp,16,checksum(pseudo+tcp))
    assert checksum(ipv4)==checksum(pseudo+tcp)==0
    return eth+ipv4+tcp,new_id


def native_targets(binary):
    assert sha(REFERENCE)==BIN_SHA256 and sha(LISTING)==LISTING_SHA256
    listing = LISTING.read_text(encoding='cp1251')
    def symbol(name):
        match = re.search(rf'^{name}:\s*\n.*?^(0x[0-9A-Fa-f]+)',listing,re.M|re.S)
        return int(match[1],16)
    assert struct.unpack_from('<I',binary,0x2364)[0]==0x2000002C
    return {mode:symbol('Drv_Ethernet_SendTCP'+mode.upper()) for mode in CONTROL},symbol('_Ether_Send'),0x2000002C


def arm_targets(folder):
    symbols = read_symbols(folder/'GOZWindow.symbols.txt')
    def lookup(prefix):
        address, = (value for name,value in symbols.items() if name.startswith(prefix))
        return address
    entries = {mode:lookup(f'DRV_ETHERNET_$$_SENDTCP{mode.upper()}$') for mode in CONTROL}
    return symbols,(entries,lookup('DRV_ETHERNET_$$_ETHER_SEND$'),lookup('U_$DRV_ETHERNET_$$_ETH_HANDLE'))


def run_cases(image, symbols, targets):
    entries, send_frame, handle = targets
    results = []
    for mode in CONTROL:
        for number,record in enumerate(records()):
            cpu = build_machine(image,symbols)
            before = b'\xa7'+record+b'\x7a'
            cpu.mem_write(RECORD-1,before)
            cpu.reg_write(UC_ARM_REG_R0,RECORD)
            packets, writes = [],[]
            instructions = 0
            lowest_sp = SP

            def instruction(machine,address,_size,_user):
                nonlocal instructions,lowest_sp
                instructions += 1
                lowest_sp = min(lowest_sp,machine.reg_read(UC_ARM_REG_SP))
                if address==send_frame:
                    assert machine.reg_read(UC_ARM_REG_R0)==handle
                    packet = machine.reg_read(UC_ARM_REG_R1)
                    size = struct.unpack('<I',machine.mem_read(packet,4))[0]
                    assert size==54,(mode,number,size)
                    packets.append(bytes(machine.mem_read(packet+4,size)))
                    machine.reg_write(UC_ARM_REG_R0,0)
                    machine.reg_write(UC_ARM_REG_PC,machine.reg_read(UC_ARM_REG_LR))

            def write(_machine,_operation,address,width,value,_user):
                writes.append((address-RECORD,width,value))

            cpu.hook_add(UC_HOOK_CODE,instruction)
            cpu.hook_add(UC_HOOK_MEM_WRITE,write,begin=RECORD-1,end=RECORD+RECORD_SIZE)
            cpu.emu_start(entries[mode]|1,EXIT,count=3000)
            packet,new_id = model(record,mode)
            expected_record = before[:1+IDENTIFIER]+struct.pack('<H',new_id)+before[3+IDENTIFIER:]
            assert packets==[packet], (mode,number,packets[0].hex() if packets else None,packet.hex())
            assert writes==[(IDENTIFIER,2,new_id)] and bytes(cpu.mem_read(RECORD-1,len(before)))==expected_record
            assert cpu.reg_read(UC_ARM_REG_PC)==EXIT and cpu.reg_read(UC_ARM_REG_SP)==SP
            results.append({'mode':mode,'case':number,'tcpFrame':packet.hex(),'updates':writes,
                            'instructions':instructions,'maxTransientStack':SP-lowest_sp})
    return results


def functional(rows):
    return [(row['mode'], row['case'], row['tcpFrame'], tuple(tuple(write) for write in row['updates']))
            for row in rows]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--artifact',type=Path,default=REFERENCE_ARM)
    args = parser.parse_args()
    snapshot = verify_snapshot(PROJECT)
    assert sha(DRIVER)==SOURCE_SHA
    native = REFERENCE.read_bytes()
    image = args.artifact/'GOZWindow.bin'
    assert sha(image)==ARM_SHA
    mparm = run_cases(native,None,native_targets(native))
    symbols,targets = arm_targets(args.artifact)
    arm = run_cases(image.read_bytes(),symbols,targets)
    assert functional(arm)==functional(mparm)
    WORK.mkdir(parents=True,exist_ok=True)
    report = {'sourceSha256':SOURCE_SHA,'mparmSha256':BIN_SHA256,'armSha256':ARM_SHA,'mparm':mparm,'arm':arm}
    (WORK/'oracle.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    assert snapshot==verify_snapshot(PROJECT) and sha(image)==ARM_SHA
    print(len(arm),'ACK/FIN frames and connection updates match the archived BIN and the wire model')


if __name__=='__main__':
    main()
