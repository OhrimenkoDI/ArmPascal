"""Compare G2T Ethernet instance binding and status writes with its listing."""

import argparse
import itertools
from unittest.mock import patch

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP

import apc
from compat.eth_mmio_f767 import BASE, G2T_DRIVER, TARGET
from run_dma_config import write
from run_f767_goz_uart import EXIT, SP, build_machine, load, read_symbols, store
from run_goz_g2t_irq_org import LISTING, LISTING_SHA
from run_goz_shuttle_timer_predicates import native
from test_goz_g2t_ethernet_flags import DRIVER, PERF


WORK = apc.ROOT / 'build/goz-g2t-ethernet-flags'
NAME = 'G2TEthFlagsProbe'
STATUS, PACKET = 0x2000F000,0x20024000
CALLS = ((0x0800CF8C,0x0800CFB0,0x20002DAA,16),(0x0800CFC4,0x0800CFE8,0x200031C6,18))
BIND_FIRST, BIND_LAST, HANDLE = 0x0801825A,0x08018260,0x20000800
IP_VALUES = (11,22,0)
PACKET_PATTERNS = (bytes(6),bytes((1,2,3,4,5,6)),bytes((222,173,190,239,222,127)),bytes([255])*6)
STATUS_SEEDS = (0,0xFFFFFFFF,0xA512DEAD,0x137FE1A4,1<<16,1<<18)


def archive():
    blocks = {
        'front':(CALLS[0][0],CALLS[0][1],tuple(range(0x0800D018,0x0800D024,4))),
        'back':(CALLS[1][0],CALLS[1][1],tuple(range(0x0800D028,0x0800D034,4))),
        'copy':(0x0800B00C,0x0800B020,()),
        'instance':(BIND_FIRST,BIND_LAST,(0x0801831C,0x08018320)),
    }
    image = native(blocks,listing=LISTING,checksum=LISTING_SHA)
    cpu = build_machine(image)
    store(cpu,HANDLE,0xDEADBEEF)
    store(cpu,HANDLE+4,0xBEEFDEAD)
    cpu.emu_start(BIND_FIRST|1,BIND_LAST,count=30)
    assert cpu.reg_read(UC_ARM_REG_PC)==BIND_LAST
    assert (load(cpu,HANDLE),load(cpu,HANDLE+4))==(BASE,0xBEEFDEAD)
    return image


def compile_probes():
    program = write(WORK/'inputs'/(NAME+'.mpas'),f'''program {NAME};
uses Drv_Ethernet;
var Packet:TEth_Pkts;
begin ARP_Process(Packet); while true do; end.
''')
    driver = write(WORK/'inputs/Drv_Ethernet.mpas',DRIVER)
    perf = write(WORK/'inputs/uPerf.mpas',PERF)
    for profile in ('debug','release'):
        with patch('compat.eth_mmio_f767.verify_project',return_value={str(driver):G2T_DRIVER}):
            apc.build(program,[driver,perf],WORK/profile,profile,target=TARGET)


def execute(image,entry,stop,mac_addresses,selected,pattern,seed,*,ip=None,symbols=None):
    cpu = build_machine(image,symbols)
    store(cpu,STATUS,seed)
    for address in mac_addresses:
        cpu.mem_write(address-1,bytes([0xA5])*34)
    if symbols is None:
        cpu.reg_write(UC_ARM_REG_R1,PACKET)
        cpu.mem_write(PACKET+3078,pattern)
    else:
        cpu.reg_write(UC_ARM_REG_R0,PACKET)
        cpu.mem_write(PACKET,pattern)
        store(cpu,PACKET+8,ip)
    events = []
    mac_layout = {address:label for address,label in zip(mac_addresses,('front','back'))}

    def observe(machine,access,address,width,value,_):
        if address==STATUS:
            if access==UC_MEM_READ:
                events.append(('read','status',width,load(machine,STATUS)))
            else:
                events.append(('write','status',width,value))
            return
        assert access!=UC_MEM_READ
        base = next(base for base in mac_addresses if base<=address<base+26)
        offset = address-base
        name = mac_layout[base]
        if offset==24:
            events.append(('write',name+' timer',width,value))
        else:
            assert 0<=offset<6 and width==1,(address,width,base)
            events.append(('write',name+' MAC',offset,value))

    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,observe,begin=STATUS,end=STATUS)
    for address in mac_addresses:
        cpu.hook_add(UC_HOOK_MEM_WRITE,observe,begin=address,end=address+25)
    cpu.emu_start(entry|1,stop,count=1500)
    assert cpu.reg_read(UC_ARM_REG_PC)==stop and cpu.reg_read(UC_ARM_REG_SP)==SP
    for index,address in enumerate(mac_addresses):
        mac = pattern if selected==index else b'\xA5'*6
        timer = b'\x0A\x00' if selected==index else b'\xA5'*2
        expected = b'\xA5'+mac+b'\xA5'*18+timer+b'\xA5'*7
        assert cpu.mem_read(address-1,len(expected))==expected
    return events


def expected(selected,pattern,seed):
    if selected is None:
        return []
    name = ('front','back')[selected]
    bit = CALLS[selected][-1]
    return [('write',name+' MAC',i,byte) for i,byte in enumerate(pattern)]+[
        ('read','status',4,seed),('write','status',4,seed|(1<<bit)),('write',name+' timer',2,10)]


def verify(archive_only):
    old_image = archive()
    old_addresses = tuple(call[2] for call in CALLS)
    variants = []
    if not archive_only:
        for profile in ('debug','release'):
            out = WORK/profile
            symbols = read_symbols(out/(NAME+'.symbols.txt'))
            entry, = (value for label,value in symbols.items() if label.startswith('DRV_ETHERNET_$$_ARP_PROCESS$'))
            addresses = tuple(symbols['U_$DRV_ETHERNET_$$_ETH_CONNECT_CAM'+side]+18 for side in ('FRONT','BACK'))
            variants.append((profile,(out/(NAME+'.bin')).read_bytes(),symbols,entry,addresses))
    archive_cases = new_cases = 0
    for pattern,seed in itertools.product(PACKET_PATTERNS,STATUS_SEEDS):
        for selected in (0,1,None):
            result = expected(selected,pattern,seed)
            if selected is not None:
                start,stop,*_ = CALLS[selected]
                archived = execute(old_image,start,stop,old_addresses,selected,pattern,seed)
                assert archived==result,(archived,result)
                archive_cases += 1
            for profile,image,symbols,entry,addresses in variants:
                observed = execute(image,entry,EXIT,addresses,selected,pattern,seed,
                                   ip=IP_VALUES[selected if selected is not None else 2],symbols=symbols)
                assert observed==result,(profile,selected,observed,result)
            new_cases += 1
    print(archive_cases,'archived RAM write traces,',new_cases,'observed cases per compiled profile' if variants else 'defined cases')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--archive-only',action='store_true')
    modes.add_argument('--reuse',action='store_true')
    args = parser.parse_args()
    if not (args.archive_only or args.reuse):
        compile_probes()
    verify(args.archive_only)


if __name__=='__main__':
    main()
