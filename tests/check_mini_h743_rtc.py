"""Exercise the native STM32H743 RTC calendar and backup registers."""
from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'tools'), str(ROOT/'tmp'/'testdeps')]
from build_mini_h743_pascal import ROOT as BUILD_ROOT, STM32CUBE
from apc import backend
from compat.armbuild import build
from compat.rtl import ensure_compact_rtl
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_CPU_ARM_CORTEX_M7, UC_ARM_REG_SP, UC_ARM_REG_XPSR

FLASH, RAM, RTC = 0x08000000, 0x24000000, 0x58004000
RCC = 0x58024400


def verify(output, timeout=False):
    data = (output/'rtc_probe.bin').read_bytes()
    text = (output/'rtc_probe.symbols.txt').read_text(encoding='ascii')
    symbols = {name: int(address, 16) for address, name in re.findall(
        r'^([0-9a-f]{8}) [TtBbDd] (\S+)$', text, re.M)}
    tick = symbols['U_$STM32H7XX_HAL_$$_UWTICK']
    stack, reset = struct.unpack_from('<II', data)
    m7 = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    m7.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for base, size in [(FLASH, 0x200000), (RAM, 0x80000), (RTC, 0x1000), (0xE000E000, 0x2000),
                       (0x58024000, 0x1000), (0x52002000, 0x1000)]:
        m7.mem_map(base, size)
    m7.mem_write(FLASH, data)
    m7.reg_write(UC_ARM_REG_SP, stack)
    m7.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    accesses = []
    clock_writes = []

    def clock_mmio(cpu, access, addr, size, value, _):
        assert size == 4
        if access == UC_MEM_READ:
            data, = struct.unpack('<I', cpu.mem_read(addr, 4))
            if addr == RCC:
                data = (data & ~0x2020000) | (0x20000 if data & (1 << 16) else 0)
                if data & (1 << 24):
                    data |= 1 << 25
            elif addr == RCC+0x10:
                data = (data & ~0x38) | ((data & 7) << 3)
            elif addr == RCC+0x70:
                data = (data & ~2) | (2 if data & 1 else 0)
            else:
                return
            cpu.mem_write(addr, struct.pack('<I', data))
        else:
            clock_writes.append((addr, value))

    def mmio(cpu, access, addr, size, value, _):
        assert size == 4
        if access == UC_MEM_READ and addr == RTC+0x0C:
            status, = struct.unpack('<I', cpu.mem_read(addr, 4))
            status &= ~0x60
            if not timeout:
                status |= 0x40 if status & 0x80 else 0x20
            cpu.mem_write(addr, struct.pack('<I', status))
        if access != UC_MEM_READ:
            accesses.append((addr-RTC, value))

    def advance(cpu, access, addr, size, value, _):
        counter, = struct.unpack('<I', cpu.mem_read(tick, 4))
        cpu.mem_write(tick, struct.pack('<I', counter + 1))

    def halt(cpu, pc, width, _):
        if pc == symbols['_haltproc']:
            cpu.emu_stop()

    m7.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, mmio, begin=RTC, end=RTC+0xCF)
    m7.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, clock_mmio, begin=0x58024400, end=0x580248FF)
    m7.hook_add(UC_HOOK_MEM_READ, advance, begin=tick, end=tick+3)
    m7.hook_add(UC_HOOK_CODE, halt)
    m7.emu_start(reset, 0, count=2_000_000)
    values = struct.unpack('<18I', m7.mem_read(symbols['RTCProbeResult'], 72))
    expected = ((3, 3, 3, 0x32F2, 1, 0, 0, 0, 0, 0, 0, 0) if timeout else
                (0, 0, 0, 0x32F2, 1, 23, 59, 17, 20, 6, 1, 1))
    assert values == (*expected, 0x600D0743, 0, 0, 0, 0x8103, 1), (timeout, values)
    assert (RCC+0x30, 0x0100025F) in clock_writes
    assert (RCC+0x4C, 0) in clock_writes
    assert [value for addr, value in clock_writes if addr == RCC+0x70][-3:] == [0x103, 0x8103, 0x8203]
    assert [value for addr, value in accesses if addr == 0x24] == [0xCA, 0x53, 0xFF] * 3
    expected_writes = [] if timeout else [(0x10, 255), (0x10, 0x7F00FF),
                                          (0, 0x235917), (4, 0x202601)]
    assert [(addr, val) for addr, val in accesses if addr in (0x10, 0, 4)] == expected_writes
    assert (0x54, 0x32F2) in accesses


def main():
    assert ROOT == BUILD_ROOT
    module = backend()
    rtl = ensure_compact_rtl(module, 'ARMV7EM', 'VFPV3_D16')
    for profile in ('debug', 'release'):
        output = ROOT/'build'/'mini-h743-pascal'/'rtc-probe'/profile
        cfg = {'name': 'rtc_probe', 'target': 'STM32H743VI', 'root': ROOT,
               'source': ROOT/'tests'/'fixtures'/'mini_h743_pascal'/'RTCProbe.pp', 'output': output,
               'compiler': ROOT/'fpc-arm'/'source'/'compiler'/'ppcrossarm.exe',
               'rtl': rtl, 'fpu': 'VFPV3_D16', 'unitPaths': [STM32CUBE]}
        with module.project_lock(output):
            build(cfg, profile, module)
        verify(output)
        verify(output, timeout=True)
        print(f'{profile}: HSE/LSE, RTC/QSPI clocks, calendar BCD, backup and error paths passed', flush=True)


if __name__ == '__main__':
    main()
