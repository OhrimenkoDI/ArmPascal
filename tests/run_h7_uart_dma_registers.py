"""Verify H7 UART actions, DMA addresses, and normal control bit updates."""

import json
import struct

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC

import apc
from compat.targets import get_target
from run_f767_goz_window_legacy_math import write
from run_goz_f401_full import adxl


WORK = apc.ROOT / 'build/h7-uart-dma-registers'
NAME = 'UartDmaRegisterProbe'
SOURCE = """program UartDmaRegisterProbe;
var Flags: DWord;
procedure RunProbe;
begin
  ORECF_UART4_ICR_bit := 1;
  IDLECF_UART4_ICR_bit := 1;
  TCCF_UART4_ICR_bit := 1;
  RXFRQ_UART4_RQR_bit := 1;
  DMAR_UART4_CR3_bit := 1;
  if (IDLE_UART4_ISR_bit=1) and (TC_UART4_ISR_bit=1) then Flags := 1;
  if BUSY_UART4_ISR_bit=1 then Flags := Flags+1;
  DMA2_S4PAR := @UART4_TDR;
  DMA2_S3PAR := @UART4_RDR;
  DMA1_S0NDTR := 11;
  DMA2_S7M1AR := $30004C00;
  DIR0_DMA2_S3CR_bit := 1;
  DMDIS_DMA2_S3FCR_bit := 0;
  GPIOAEN_bit := 1;
  SRAM1EN_RCC_AHB2ENR_bit := 1;
  DMAMUX1_C12CR := 64;
end;
begin
  RunProbe;
  while true do;
end.
"""
# Expected bus operations derived independently from the reference register offsets.
EXPECTED = (
    ('write',0x40004C20,8), ('write',0x40004C20,16), ('write',0x40004C20,64),
    ('write',0x40004C18,8),
    ('read',0x40004C08,0x1000), ('write',0x40004C08,0x1040),
    ('read',0x40004C1C,0x10), ('read',0x40004C1C,0x40), ('read',0x40004C1C,0x10000),
    ('write',0x40020478,0x40004C28), ('write',0x40020460,0x40004C24),
    ('write',0x40020014,11), ('write',0x400204C8,0x30004C00),
    ('read',0x40020458,0x400), ('write',0x40020458,0x440),
    ('read',0x4002046C,0x25), ('write',0x4002046C,0x21),
    ('read',0x580244E0,0x10), ('write',0x580244E0,0x11),
    ('read',0x580244DC,0x40), ('write',0x580244DC,0x20000040),
    ('write',0x40020830,64),
)


def verify(out, target):
    image = (out/(NAME+'.bin')).read_bytes()
    symbols = {parts[2]: int(parts[0],16)
               for line in (out/(NAME+'.symbols.txt')).read_text().splitlines()
               if len(parts := line.split()) == 3}
    main = symbols['PASCALMAIN']
    run, = (value for name,value in symbols.items() if name.endswith('_$$_RUNPROBE'))
    flags, = (value for name,value in symbols.items() if name.endswith('_$$_FLAGS'))
    cpu, _ = adxl.prepare_image(image, target, flash_base=target.flash_base, stop_before=main)
    events = []

    def bus(uc, access, addr, width, value, _user):
        i = len(events)
        assert i<len(EXPECTED) and width==4, (i,addr,width)
        wanted = EXPECTED[i]
        if access==UC_MEM_READ:
            assert wanted[:2]==('read',addr), (i,addr,wanted)
            value = wanted[2]
            uc.mem_write(addr,struct.pack('<I',value))
        event = ('read' if access==UC_MEM_READ else 'write',addr,value)
        assert event==wanted, (i,event,wanted)
        events.append(event)

    for begin,end in ((0x40000000,0x40030000),(0x58024000,0x580247FF)):
        cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,bus,begin=begin,end=end)
    cpu.reg_write(UC_ARM_REG_LR,main|1)
    cpu.emu_start(run|1,0,count=2000)
    assert cpu.reg_read(UC_ARM_REG_PC)==main
    assert tuple(events)==EXPECTED and bytes(cpu.mem_read(flags,4))==b'\x02\0\0\0'
    return events


def main():
    source = write(WORK / (NAME+'.mpas'), SOURCE)
    report = {}
    for part in ('STM32H743VI','STM32H723ZG'):
        target = get_target(part)
        report[part] = {}
        for profile in ('debug','release'):
            out = WORK / part / profile
            built = apc.build(source,[],out,profile,target=part,libraries=['uart-dma-registers-h7'])
            events = verify(out,target)
            report[part][profile] = {'events':events,'binSha256':built['sha256']}
            print(part, profile, len(events),'verified UART/DMA transactions',flush=True)
    (WORK/'machine.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
