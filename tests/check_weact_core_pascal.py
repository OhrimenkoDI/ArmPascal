"""Run the native WeAct RTC binaries against a Cortex-M0 peripheral model."""
import re
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'tools'), str(ROOT/'tmp'/'testdeps')]
from build_weact_core_pascal import build
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M0

FLASH, RAM = 0x08000000, 0x20000000
RTC, USART, RCC, GPIO = 0x40002800, 0x40013800, 0x40021000, 0x50000000
SYST_RVR = 0xE000E014


def verify(output, target, rtc_clock):
    image = (output/'arm_pascal.bin').read_bytes()
    symbols = dict((name, int(addr, 16)) for addr, name in re.findall(
        r'^([0-9a-f]{8}) [TtBbDd] (\S+)$', (output/'arm_pascal.symbols.txt').read_text(), re.M))
    stack, reset = struct.unpack_from('<II', image)
    assert struct.unpack_from('<I', image, 60)[0] == (symbols['SysTick_Handler'] | 1)
    c0 = target == 'STM32C011F6'
    assert stack == RAM + (0x1800 if c0 else 0x2000)
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M0)
    for base, size in [(FLASH, 0x10000), (RAM, 0x2000), (0x40000000, 0x24000),
                       (GPIO, 0x1000), (0xE000E000, 0x1000)]:
        cpu.mem_map(base, size)
    cpu.mem_write(FLASH, image)
    cpu.reg_write(UC_ARM_REG_SP, stack)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)

    def get(addr):
        return int.from_bytes(cpu.mem_read(addr, 4), 'little')

    def put(addr, value):
        cpu.mem_write(addr, struct.pack('<I', value))

    writes, calendar_reads, tx = [], [], bytearray()
    press = 0

    def registers(machine, action, addr, size, value, _):
        nonlocal press
        if symbols['uwTick'] <= addr < symbols['uwTick']+4:
            if action == UC_MEM_READ:
                assert size == 4
                put(addr, get(addr) + 60)
            return
        assert size == 4, (hex(addr), size)
        if action == UC_MEM_READ:
            if addr == RCC:
                curr = get(addr)
                put(addr, curr | (1 << 10) | ((curr & (1 << 24)) << 1))
            elif addr == RCC+8:
                put(addr, (get(addr) & ~0x38) | ((get(addr) & 7) << 3))
            elif addr in (RCC+0x5C, RCC+0x60) and get(addr) & 1:
                put(addr, get(addr) | 2)
            elif addr == RTC+0x0C:
                put(addr, get(addr) | 0x60)
            elif addr == USART+0x1C:
                put(addr, 0x6000C0)
            elif addr in (RTC, RTC+4):
                calendar_reads.append(addr)
                assert calendar_reads[-2:] != [RTC, RTC]
                put(addr, 0x192358 if addr == RTC else 0x263231)
            elif addr == GPIO+0x10 and tx.endswith(b'\r\n'):
                put(addr, 1 << 14)
                press += 1
            return
        writes.append((addr, value))
        if addr == USART+0x28:
            tx.append(value)
        elif addr == GPIO+0x18:
            put(GPIO+0x14, (get(GPIO+0x14) | (value & 65535)) & ~(value >> 16))
            if press and value == 1 << 4:
                machine.emu_stop()

    for start, end in ((0x40000000, 0x40023FFF), (GPIO, GPIO+0x2B), (SYST_RVR, SYST_RVR+3),
                       (symbols['uwTick'], symbols['uwTick']+3)):
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, registers, begin=start, end=end)
    cpu.emu_start(reset, 0, count=200_000)
    assert tx == b'2026.12.31 19:23 58\r\n' and press > 0, (tx, press)
    assert calendar_reads == [RTC, RTC+4], calendar_reads
    assert get(RCC+0x5C) & 0x300 == (0x100 if rtc_clock == 'LSE' else 0x200)
    assert (RTC+0x10, 0x7F00FF if rtc_clock == 'LSE' else 0x7F00F9) in writes
    assert (RTC+4, 0x232101) in writes
    assert (USART+0x0C, 417 if c0 else 556) in writes
    assert (SYST_RVR, 47999 if c0 else 63999) in writes
    assert (0x40022000, 1 if c0 else 2) in writes
    if c0:
        assert not any(addr == RCC+0x0C for addr, _ in writes)
    else:
        assert (RCC+0x0C, 0x32020802 if target == 'STM32G031F8' else 0x30020802) in writes
    link = (output/'arm_pascal.map').read_text(encoding='ascii')
    objects = re.findall(r'^LOAD .+\\([^\\]+)$', link, re.M)
    assert {'main.o', 'weact_m0.o', 'rtc.o', 'usart.o', 'board.o', 'startup.o'} <= set(objects)
    assert all(not obj.endswith(('.a', '.c.o')) for obj in objects)


def main():
    for target in ('STM32C011F6', 'STM32G030F6', 'STM32G031F8'):
        for profile in ('debug', 'release'):
            output = ROOT/'build'/'weact-core-pascal'/target/profile
            build(target, profile, output)
            verify(output, target, 'LSE')
            print(f'{target}/{profile}: RTC, UART bytes, LED and clock MMIO passed')
        output = ROOT/'build'/'weact-core-pascal'/target/'lsi-test'
        build(target, 'release', output, 'LSI')
        verify(output, target, 'LSI')
        print(f'{target}/release: LSI and corrected RTC prescaler passed')


if __name__ == '__main__':
    main()
