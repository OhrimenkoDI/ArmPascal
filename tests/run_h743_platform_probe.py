"""Build and execute neutral GPIO and interrupt-wrapper probes for STM32H743VI."""

import argparse
import json
from pathlib import Path
import struct

from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
                     UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB)
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R4, UC_ARM_REG_SP,
                               UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7)

import apc
from compat.targets import get_target


TARGET = get_target('STM32H743VI')
NAME = 'H743PlatformProbe'
WORK = apc.ROOT / 'build/h743-platform-probe'
PORT = 0x58020000
IDR_C = 0x58020810
ODR_K = 0x58022814
EXIT = 0x081FFFF0
COMPLETE = 0x600D0743
SEED = 0x12340001
VECTORS = {15: 1, 134: 2, 135: 4, 145: 8, 117: 16}
SOURCE = '''program H743PlatformProbe;
var
  InputC : sbit at GPIOC_IDR.2;
  OutputK : sbit at GPIOK_ODR.15;
  Bindings, BeforeBit, AfterBit : dword;
procedure Tick; iv IVT_INT_SysTick; ics ICS_AUTO;
begin Bindings := Bindings or 1; end;
procedure Timer; iv IVT_INT_TIM17; ics ICS_AUTO;
begin Bindings := Bindings or 2; end;
procedure Wake; iv IVT_INT_MDIOS_WKUP; ics ICS_AUTO;
begin Bindings := Bindings or 4; end;
procedure Transfer; iv IVT_INT_BDMA_CH0; ics ICS_AUTO;
begin Bindings := Bindings or 8; end;
procedure Usb; iv IVT_INT_OTG_FS; ics ICS_AUTO;
begin Bindings := Bindings or 16; end;
begin
  BeforeBit := InputC;
  OutputK := BeforeBit;
  AfterBit := OutputK;
  if AfterBit=BeforeBit then Bindings := $600D0743 + AfterBit;
  while true do;
end.
'''


def trace(artifact, input_value):
    binary = (artifact / (NAME + '.bin')).read_bytes()
    symbols = {parts[2]: int(parts[0], 16) for line in (artifact / (NAME + '.symbols.txt')).read_text().splitlines()
               if len(parts := line.split()) == 3}
    vectors = struct.unpack_from('<166I', binary)
    assert all(vectors[16 + irq] == 0 for irq in TARGET.reserved_irqs)
    assert all(vectors[i] == symbols[f'APC_ENTRY_{i}'] | 1 for i in VECTORS)
    state = symbols[f'U_$P${NAME.upper()}_$$_BINDINGS']
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for address,size in ((TARGET.flash_base, TARGET.flash_bytes), (TARGET.ram_base, TARGET.ram_bytes),
                         (PORT, 0x3000), (0xE000E000, 0x2000)):
        cpu.mem_map(address, size)
    cpu.mem_write(TARGET.flash_base, binary)
    cpu.mem_write(TARGET.ram_base, b'\xA5' * TARGET.ram_bytes)
    cpu.mem_write(IDR_C, struct.pack('<I', input_value << 2))
    cpu.mem_write(ODR_K, struct.pack('<I', SEED))
    cpu.reg_write(UC_ARM_REG_SP, vectors[0])
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    events = []
    observed_completion = []
    zero_cursor = TARGET.ram_base

    def observe(machine, operation, address, width, value, _):
        nonlocal zero_cursor
        if zero_cursor < TARGET.stack_top and TARGET.ram_base <= address < TARGET.stack_top:
            assert (operation != UC_MEM_READ and address == zero_cursor
                    and width in (4, 8) and value == 0), (operation, hex(address), width, value)
            zero_cursor += width
        if address == state and operation != UC_MEM_READ and value == COMPLETE + input_value:
            observed_completion.append(value)
            machine.emu_stop()
        if PORT <= address < PORT + 0x3000:
            events.append((address, width, None if operation == UC_MEM_READ else value))

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, observe)
    cpu.emu_start(vectors[1], 0, count=2_000_000)
    assert events == [(IDR_C, 4, None), (ODR_K, 4, None),
                      (ODR_K, 4, SEED | (input_value << 15)), (ODR_K, 4, None)], events
    assert observed_completion == [COMPLETE + input_value]
    assert zero_cursor == TARGET.stack_top

    def alignment(machine, address, width, _):
        assert machine.reg_read(UC_ARM_REG_SP) % 8 == 0

    for vector in VECTORS:
        address = symbols[f'APC_ISR_{vector}']
        cpu.hook_add(UC_HOOK_CODE, alignment, begin=address, end=address)
    stack = TARGET.stack_top - 0x104
    for alignment_offset in (0, 4):
        cpu.mem_write(state, bytes(4))
        value = 0
        for vector, contribution in VECTORS.items():
            cpu.reg_write(UC_ARM_REG_SP, stack + alignment_offset)
            cpu.reg_write(UC_ARM_REG_R4, SEED)
            cpu.reg_write(UC_ARM_REG_LR, EXIT | 1)
            cpu.emu_start(vectors[vector], EXIT, count=500)
            assert cpu.reg_read(UC_ARM_REG_PC) == EXIT and cpu.reg_read(UC_ARM_REG_R4) == SEED
            assert cpu.reg_read(UC_ARM_REG_SP) == stack + alignment_offset
            value |= contribution
            assert struct.unpack('<I', cpu.mem_read(state, 4))[0] == value
    return {'startupZeroBytes': zero_cursor - TARGET.ram_base,
            'gpioEvents': events, 'wrapperInvocations': 2 * len(VECTORS)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse', action='store_true')
    args = parser.parse_args()
    WORK.mkdir(parents=True, exist_ok=True)
    source = WORK / (NAME + '.mpas')
    source.write_bytes(SOURCE.replace('\n', '\r\n').encode('ascii'))
    report = {}
    for profile in ('debug', 'release'):
        output = WORK / profile
        meta = (json.loads((output / 'build-result.json').read_bytes()) if args.reuse else
                apc.build(source, [], output, profile, target=TARGET.name))
        listing = (output / (NAME + '.disasm.txt')).read_text(encoding='ascii')
        startup = listing.split('<_START>:', 1)[1].split('<_haltproc>:', 1)[0]
        assert 'strd' in startup and 'dsb' in startup
        assert {item['vectorIndex'] for item in meta['interruptBindings']} == VECTORS.keys()
        report[profile] = {'flashBytes': meta['flashBytes'], 'sha256': meta['sha256'],
                           'checks': [trace(output, bit) for bit in (0, 1)]}
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print('H743VI Debug and Release: 4 AXI SRAM initializations, 4 GPIO traces and 40 wrapper calls passed')


if __name__ == '__main__':
    main()
