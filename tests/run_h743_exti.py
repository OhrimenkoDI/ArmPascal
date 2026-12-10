"""Check H743 EXTI pending semantics and precise NVIC priority stores."""
import json
import struct

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7

import apc
from compat.targets import get_target
from run_f767_goz_uart import read_symbols


WORK = apc.ROOT / 'build/h743-exti'
NAME = 'H743EXTIProbe'
TARGET = get_target('STM32H743VI')
LIBRARIES = ('exti-registers-h743', 'nvic-h743')
MARKER = 0x600D0005
IRQ_MARKER = 0x1C000005
EXTI, SYSCFG, RCC = 0x58000000, 0x58000400, 0x58024400
IPR, ISER = 0xE000E400, 0xE000E100
PIN5, PIN6 = 1 << 5, 1 << 6

SOURCE = f"""program {NAME};
var Results: array[0..4] of DWord;
    Pending6: sbit at EXTI_CPUPR1.B6;

procedure ServiceEXTI(); iv IVT_INT_EXTI9_5; ics ICS_AUTO;
begin
  if PR5_bit then begin
    PR5_bit := 1;
    Results[3] := {IRQ_MARKER};
    Results[4] := EXTI_CPUPR1;
  end;
end;

begin
  SYSCFGEN_bit := 1;
  SYSCFG_EXTICR2 := (SYSCFG_EXTICR2 and not $FF0) or $110;
  EXTI_RTSR1 := EXTI_RTSR1 or $60;
  EXTI_FTSR1 := EXTI_FTSR1 and not $60;
  EXTI_CPUPR1 := $60;
  EXTI_CPUIMR1 := EXTI_CPUIMR1 or $60;
  EXTI_SWIER1 := $20;
  EXTI_SWIER1 := $40;
  if PR5_bit then Results[0] := EXTI_CPUPR1;
  PR5_bit := 1;
  if not PR5_bit then Results[1] := EXTI_CPUPR1;
  Pending6 := 1;

  NVIC_SetIntPriority(IVT_INT_ADC, 6);
  NVIC_SetIntPriority(IVT_INT_EXTI9_5, 9);
  NVIC_IntEnable(IVT_INT_EXTI9_5);
  Results[2] := {MARKER};
  EXTI_SWIER1 := $20;
  while true do;
end.
"""


def verify(out):
    symbols = read_symbols(out / (NAME + '.symbols.txt'))
    result, = (value for name, value in symbols.items() if name.endswith('_$$_RESULTS'))
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for address, size in ((TARGET.flash_base, TARGET.flash_bytes), (TARGET.ram_base, TARGET.ram_bytes),
                          (EXTI, 0x1000), (RCC & ~0xFFF, 0x1000), (0xE000E000, 0x2000)):
        cpu.mem_map(address, size)

    def put(address, value):
        cpu.mem_write(address, struct.pack('<I', value))

    def read(address):
        return struct.unpack('<I', cpu.mem_read(address, 4))[0]

    put(RCC + 0xF4, 0x10000)
    put(SYSCFG + 0x0C, 0xFFFF)
    put(EXTI + 4, PIN5 | 1)
    put(IPR + 20, 0x00A0D0E0)
    blob = (out / (NAME + '.bin')).read_bytes()
    cpu.mem_write(TARGET.flash_base, blob)
    stack, reset = struct.unpack_from('<II', blob)
    cpu.reg_write(UC_ARM_REG_SP, stack)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    pending = 0
    exti_events, clock_events, nvic_writes = [], [], []

    def observe(machine, operation, address, width, value, _):
        nonlocal pending
        reading = operation == UC_MEM_READ
        if address == RCC + 0xF4:
            clock_events.append(None if reading else value)
        if address == EXTI + 0x88:
            exti_events.append(('read' if reading else 'clear', width, pending if reading else value))
            if reading:
                put(address, pending)
            else:
                pending &= ~value
        if address == EXTI + 8 and not reading:
            pending |= value
            if len(exti_events) == 7:
                machine.emu_stop()
        if not reading and (address == ISER or IPR <= address < IPR + 150):
            nvic_writes.append((address, width, value))

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, observe)
    cpu.emu_start(reset, 0, count=400000)
    assert (read(result), read(result + 4), read(result + 8)) == (0x60, 0x40, MARKER)
    assert exti_events == [
        ('clear', 4, 0x60), ('read', 4, 0x60), ('read', 4, 0x60),
        ('clear', 4, 0x20), ('read', 4, 0x40), ('read', 4, 0x40), ('clear', 4, 0x40),
    ], exti_events
    assert pending == PIN5
    assert clock_events == [None, 0x10002, None], clock_events
    assert nvic_writes == [(IPR + 18, 1, 0x60), (IPR + 23, 1, 0x90), (ISER, 4, 1 << 23)]
    assert read(IPR + 20) == 0x90A0D0E0
    assert read(SYSCFG + 0x0C) == 0xF11F
    assert read(EXTI) == PIN5 | PIN6 and read(EXTI + 4) == 1
    assert read(EXTI + 0x80) == PIN5 | PIN6
    return {'extiEvents': exti_events, 'clockEvents': clock_events, 'nvicWrites': nvic_writes}


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    source = WORK / (NAME + '.mpas')
    source.write_bytes(SOURCE.replace('\n', '\r\n').encode('ascii'))
    results = {}
    for profile in ('debug', 'release'):
        out = WORK / profile
        built = apc.build(source, [], out, profile, target=TARGET.name, libraries=LIBRARIES)
        results[profile] = {'sha256': built['sha256'], **verify(out)}
        print(profile, 'H743 EXTI selective flag clear and NVIC byte writes verified')
    (WORK / 'results.json').write_text(json.dumps(results, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
