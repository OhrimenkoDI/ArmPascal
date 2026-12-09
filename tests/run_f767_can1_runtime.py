"""Compare the F767 CAN1 runtime with the archived GOZ-G2T machine code."""

import argparse
from pathlib import Path

from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_SP

import apc
from compat import armbuild
from compat.rtl import ensure_compact_rtl, sha
from compat.targets import TARGETS
from run_f767_goz_uart import build_machine, load, read_symbols, store
from run_f767_i2c2_runtime import call


TARGET=TARGETS['STM32F767ZI']
WORK=apc.ROOT/'build/f767-can1-runtime'
NATIVE_SHA='5d61a34a2e54a3f4a3bf61de1a880bbb2a19f51f90dbd3550caefc15fec629ac'
REG=0x40006400
BOOT_REGISTERS=(0x40023840,0x40023830,0x40020c00,0x40020c04,0x40020c08,0x40020c0c,0x40020c20,
                REG,REG+4,REG+0x1c,REG+0x200,REG+0x20c,REG+0x21c,REG+0x240,REG+0x244)
GLOBALS=('BUFFER','FLAGS','IDENTIFIER','DATALENGTH','VALUE')
SOURCE="""program CanProbe;
{$mode objfpc}{$H-}
uses MikroCAN1F767;
var Buffer: array[0..7] of Byte;
    Flags, Identifier: LongWord;
    DataLength: Word;
    Value: Byte;
procedure StartCan;
begin
 CAN1InitializeAdvanced(1,6,15,2,0,$FFFFFFFF,@_GPIO_MODULE_CAN1_PD01);
 CAN1SetOperationMode(_CAN_OperatingMode_Initialization);
 CANSetFilter(0,0,_CAN_FILTER_ENABLED);
 CANSetMask(0,0,_CAN_FILTER_ENABLED);
 CAN1SetOperationMode(_CAN_OperatingMode_Normal);
end;
procedure ProbeRead;
begin
 Value:=CAN1Read(0,Identifier,Buffer,DataLength,Flags);
end;
procedure ProbeWrite;
begin
 Value:=CAN1Write(Identifier,Buffer,DataLength,Flags);
end;
begin
 StartCan;
 ProbeRead;
 ProbeWrite;
 while True do;
end.
"""


def initialization(image,entry):
    cpu=build_machine(image)

    def ack_mode(uc,kind,addr,size,value,unused):
        assert size==4 and addr==REG
        store(uc,REG+4,value&3)

    cpu.hook_add(UC_HOOK_MEM_WRITE,ack_mode,begin=REG,end=REG+3)
    call(cpu,entry)
    return tuple(load(cpu,address) for address in BOOT_REGISTERS)


def receive(image,entry,ram,raw_id,native):
    cpu=build_machine(image)
    data,flags,identifier,length,value=(ram[key] for key in GLOBALS)
    store(cpu,flags,0x786543ff)
    cpu.mem_write(length,b'\xbb\x99')
    cpu.mem_write(data,b'\xa5'*8)
    for address,number in ((REG+0x0C,1),(REG+0x1B0,raw_id),(REG+0x1B4,6),
                           (REG+0x1B8,0x04030201),(REG+0x1BC,0x08070605)):
        store(cpu,address,number)
    if native:
        store(cpu,cpu.reg_read(UC_ARM_REG_SP),flags)
        result=call(cpu,entry,0,identifier,data,length)
    else:
        call(cpu,entry)
        result=cpu.mem_read(value,1)[0]
    return (load(cpu,identifier),load(cpu,flags),bytes(cpu.mem_read(length,2)),
            bytes(cpu.mem_read(data,8)),result)


def transmit(image,entry,ram,mailbox,native):
    cpu=build_machine(image)
    data,flags,identifier,length,value=(ram[key] for key in GLOBALS)
    cpu.mem_write(data,bytes(range(1,9)))
    store(cpu,REG+8,0 if mailbox is None else 1<<(26+mailbox))
    if native:
        result=call(cpu,entry,0x123,data,6,0xFF)
    else:
        store(cpu,flags,0xFF)
        store(cpu,identifier,0x123)
        cpu.mem_write(length,b'\x06\x00')
        call(cpu,entry)
        result=cpu.mem_read(value,1)[0]
    registers=() if mailbox is None else tuple(
        load(cpu,REG+0x180+mailbox*16+offset) for offset in (0,4,8,12))
    return (*registers,result)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('native',type=Path)
    args=parser.parse_args()
    assert sha(args.native)==NATIVE_SHA
    native=args.native.read_bytes()
    ram={key:0x20000100+i*16 for i,key in enumerate(GLOBALS)}
    reference=initialization(native,0x08017B20)
    raw_ids=(0x123<<21,(0x1ABCDE0<<3)|6)
    rx=[receive(native,0x080016AC,ram,raw,True) for raw in raw_ids]
    mailboxes=(0,1,2,None)
    tx=[transmit(native,0x08001688,ram,mailbox,True) for mailbox in mailboxes]
    assert [row[-1] for row in tx]==[0,1,2,255]
    assert reference[9]==0x001E0005

    WORK.mkdir(exist_ok=True,parents=True)
    source=WORK/'CanProbe.pp'
    source.write_bytes(SOURCE.replace('\n','\r\n').encode('ascii'))
    backend=apc.backend()
    rtl=ensure_compact_rtl(backend,TARGET.arch,TARGET.hardware_fpu)
    for profile in ('debug','release'):
        out=WORK/profile
        cfg={'root':apc.ROOT,'name':source.stem,'source':source,'output':out,
             'compiler':apc.ROOT/'fpc-arm/source/compiler/ppcrossarm.exe','rtl':rtl,'board':apc.ROOT/'fpc-arm/board',
             'unitPaths':[apc.ROOT/'libraries/stm32'],'target':TARGET.name,'fpu':TARGET.hardware_fpu}
        with backend.project_lock(out):
            armbuild.build(cfg,profile,backend)
        image=(out/'CanProbe.bin').read_bytes()
        symbols=read_symbols(out/'CanProbe.symbols.txt')
        ram={key:symbols['U_$P$CANPROBE_$$_'+key] for key in GLOBALS}
        assert initialization(image,symbols['P$CANPROBE_$$_STARTCAN'])==reference
        assert [receive(image,symbols['P$CANPROBE_$$_PROBEREAD'],ram,raw,False) for raw in raw_ids]==rx
        assert [transmit(image,symbols['P$CANPROBE_$$_PROBEWRITE'],ram,mailbox,False) for mailbox in mailboxes]==tx
        print(f'{profile}: seven archive-matched CAN1 cases')


if __name__=='__main__':
    main()
