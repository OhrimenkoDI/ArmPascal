"""Trace IOProbe on Cortex-M7 using memory cells only. Never run on hardware."""
import json
from pathlib import Path
import struct
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tmp/testdeps')]
import apc
import arm_emulator as model
from compat.targets import get_target


SOURCE = """program IOProbe;
var Results:array[0..1] of DWord;
begin
  if (GPIOB_IDR and $200)=0 then GPIOC_BSRR:=$200 else GPIOA_BSRR:=$2000000;
  TIM13EN_bit:=1;
  while not TIM13EN_bit do nop;
  TIM13RST_bit:=1;
  TIM13RST_bit:=0;
  TIM13_CR1:=0;
  TIM13_CCER:=0;
  TIM13_CCMR1_Output:=0;
  TIM13_CNT:=0;
  TIM13_DIER:=0;
  TIM13_SR:=0;
  TIM13_PSC:=1;
  TIM13_ARR:=100;
  TIM13_CCR1:=0;
  TIM13_EGR:=1;
  OC1M1_TIM13_CCMR1_Output_bit:=0;
  OC1M2_TIM13_CCMR1_Output_bit:=0;
  OC1PE_TIM13_CCMR1_Output_bit:=0;
  CC1E_TIM13_CCER_bit:=0;
  ARPE_TIM13_CR1_bit:=0;
  CEN_TIM13_CR1_bit:=0;
  Results[0]:=0;
  Results[1]:=$60131613;
  while true do;
end.
"""
TARGET = get_target('STM32H743VI')
LIBRARIES = ('timer-registers-h7', 'gpio-h7')
WORD = struct.Struct('<I')
IDR_B, BSRR_A, BSRR_C = 0x58020410, 0x58020018, 0x58020818
ENABLE, RESET = 0x580244E8, 0x58024490
TIM13 = 0x40001C00
CR1, EGR, CCMR1, CCER = TIM13, TIM13+0x14, TIM13+0x18, TIM13+0x20


def expected(idr, initial, delays, seeds):
    def read(address, value):
        return ('read', address, 4, value)

    def write(address, value):
        return ('write', address, 4, value)

    enabled, disabled = initial | 0x80, initial & ~0x80
    events = [read(IDR_B, idr),
              write(BSRR_A, 0x2000000) if idr & 0x200 else write(BSRR_C, 0x200),
              read(ENABLE, initial), write(ENABLE, enabled), read(ENABLE, enabled)]
    events.extend([read(ENABLE, disabled)] * delays)
    events.extend([read(ENABLE, enabled), read(RESET, initial), write(RESET, enabled),
                   read(RESET, enabled), write(RESET, disabled)])
    for offset, value in ((0, 0), (0x20, 0), (0x18, 0), (0x24, 0), (0x0C, 0),
                          (0x10, 0), (0x28, 1), (0x2C, 100), (0x34, 0), (0x14, 1)):
        events.append(write(TIM13+offset, value))
    words = seeds.copy()
    for address, bit in ((CCMR1, 5), (CCMR1, 6), (CCMR1, 3), (CCER, 0), (CR1, 7), (CR1, 0)):
        events.append(read(address, words[address]))
        words[address] &= ~(1 << bit)
        events.append(write(address, words[address]))
    return events


def trace(out, idr, initial, delays, neighbors):
    start = model.Uc.emu_start
    events = []
    # Synthetic neighboring bits, never a hardware configuration. CEN and CC1E stay clear.
    seeds = {CCMR1: neighbors, CCER: neighbors & ~1, CR1: neighbors & ~1}
    clock_reads = 0

    def observe(cpu, operation, address, width, value, user):
        nonlocal clock_reads
        if operation == model.UC_MEM_READ:
            if address == ENABLE:
                clock_reads += 1
                # Reads 1 and 2 belong to the update and its mandatory readback.
                # Hold the poll low, then release it to prove the loop re-reads.
                if delays and 3 <= clock_reads <= 3+delays:
                    level = 0x80 if clock_reads == 3+delays else 0
                    cpu.mem_write(ENABLE, WORD.pack((initial & ~0x80) | level))
            value = int.from_bytes(cpu.mem_read(address, width), 'little')
            events.append(('read', address, width, value))
        else:
            events.append(('write', address, width, value))
            if address == EGR:
                # After the direct zero stores, seed cells before the first bit update.
                for cell, payload in seeds.items():
                    cpu.mem_write(cell, WORD.pack(payload))

    def instrument(cpu, *args, **kwargs):
        for page in (0x40001000, 0x58020000, 0x58024000):
            cpu.mem_map(page, 0x1000)
        for address, value in ((IDR_B, idr), (ENABLE, initial), (RESET, initial)):
            cpu.mem_write(address, WORD.pack(value))
        cpu.hook_add(model.UC_HOOK_MEM_READ | model.UC_HOOK_MEM_WRITE, observe,
                     begin=0x40000000, end=0x5FFFFFFF)
        return start(cpu, *args, **kwargs)

    with patch.object(model.Uc, 'emu_start', instrument):
        values, stats = model.execute_target(out, 'IOProbe', 1, 0x60131613, TARGET, instruction_limit=200000)
    assert values == [0], values
    reference = expected(idr, initial, delays, seeds)
    assert events == reference, (events, reference)
    return dict(idr=idr, initial=initial, delayedReads=delays, neighbors=neighbors,
                instructions=stats['executedInstructions'], events=events)


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    root = Path(tempfile.mkdtemp(prefix='timergpio-', dir=ROOT/'build'))
    print(root, flush=True)
    source = root/'IOProbe.mpas'
    source.write_bytes(SOURCE.replace('\n', '\r\n').encode('ascii'))
    report = dict(hardwareTested=False, model='Cortex-M7, synthetic MMIO cells')
    for mode in ('debug', 'release'):
        out = root/mode
        image = apc.build(source, [], out, mode, target=TARGET.name, libraries=LIBRARIES)
        cases = [trace(out, *args) for args in (
            (0, 0, 0, 0), (0xFFFF, 0xFFFFFFFF, 0, 0xFFFFFFFF),
            (0xFDFF, 0xAAAAAAAA, 2, 0x55555555), (0x200, 0x55555555, 2, 0xAAAAAAAA))]
        report[mode] = dict(sha256=image['sha256'], tests=cases)
        print(mode, 'verified MMIO event counts:', [len(case['events']) for case in cases])
    (root/'verified.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
