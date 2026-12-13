"""Verify that the native QUADSPI driver performs the intended ARM MMIO."""
from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'tools'), str(ROOT/'tmp'/'testdeps')]
from build_mini_h743_pascal import EXAMPLES, STM32CUBE
from apc import backend
from compat.armbuild import build
from compat.rtl import ensure_compact_rtl
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_CPU_ARM_CORTEX_M7, UC_ARM_REG_SP, UC_ARM_REG_XPSR

FLASH, RAM, QSPI = 0x08000000, 0x24000000, 0x52005000
GPIOB, GPIOD, GPIOE = 0x58020400, 0x58020C00, 0x58021000
RCC_AHB3ENR, RCC_AHB4ENR = 0x580244D4, 0x580244E0


def verify(output):
    data = (output/'qspi_probe.bin').read_bytes()
    text = (output/'qspi_probe.symbols.txt').read_text(encoding='ascii')
    symbols = {name: int(address, 16) for address, name in re.findall(
        r'^([0-9a-f]{8}) [TtBbDd] (\S+)$', text, re.M)}
    tick = symbols['U_$STM32H7XX_HAL_$$_UWTICK']
    stack, reset = struct.unpack_from('<II', data)
    m7 = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    m7.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for base, size in [(FLASH, 0x200000), (RAM, 0x80000), (QSPI, 0x1000), (0xE000E000, 0x2000),
                       (0x58020000, 0x2000), (0x58024000, 0x1000)]:
        m7.mem_map(base, size)
    m7.mem_write(FLASH, data)
    m7.reg_write(UC_ARM_REG_SP, stack)
    m7.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    incoming = iter([0x12, 0xAB])
    transactions = []
    pins = []

    def mmio(cpu, access, addr, size, value, _):
        offset = addr-QSPI
        assert size == (1 if offset == 0x20 else 4), (offset, size)
        if access == UC_MEM_READ:
            if offset == 0x20:
                cpu.mem_write(addr, bytes([next(incoming)]))
            return
        transactions.append((offset, value))
        if offset == 0x00 and value & 2:
            status = 2
        elif offset == 0x14:
            mode = (value >> 26) & 3
            status = 0
            if value & 255 != 0x99:
                status = [6, 6, 8, 32][mode]
        else:
            return
        cpu.mem_write(QSPI+8, struct.pack('<I', status))

    def advance(cpu, access, addr, size, value, _):
        counter, = struct.unpack('<I', cpu.mem_read(tick, 4))
        cpu.mem_write(tick, struct.pack('<I', counter + 1))

    def board(cpu, access, addr, size, value, _):
        assert size == 4
        pins.append((addr, value))

    def halt(cpu, pc, width, _):
        if pc == symbols['_haltproc']:
            cpu.emu_stop()

    m7.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, mmio, begin=QSPI, end=QSPI+0x34)
    for base in (GPIOB, GPIOD, GPIOE):
        m7.hook_add(UC_HOOK_MEM_WRITE, board, begin=base, end=base+0x28)
    for gate in (RCC_AHB3ENR, RCC_AHB4ENR):
        m7.hook_add(UC_HOOK_MEM_WRITE, board, begin=gate, end=gate+3)
    m7.hook_add(UC_HOOK_MEM_READ, advance, begin=tick, end=tick+3)
    m7.hook_add(UC_HOOK_CODE, halt)
    m7.emu_start(reset, 0, count=2_000_000)
    values = struct.unpack('<13I', m7.mem_read(symbols['QSPIProbeResult'], 52))
    assert values == (0, 0, 0, 0, 0xAB12, 0, 0, 0, 0, 2, 0, 3, 0x600D0743), values
    fields = dict(transactions)
    assert fields[4] == 0x160701
    assert [value for offset, value in transactions if offset == 0x18] == [0x123456, 0x123456, 0x123456]
    assert [value for offset, value in transactions if offset == 0x20] == [2]
    assert fields[0x1C] == 0xFF and fields[0x24] == 1 and fields[0x28] == 0 and fields[0x2C] == 16
    control = [value for offset, value in transactions if offset == 0x14]
    assert [(value >> 26) & 3 for value in control] == [0, 0, 1, 0, 2, 3, 0]
    assert any(value & 2 for offset, value in transactions if offset == 0)
    assert [value for addr, value in pins if addr == RCC_AHB3ENR] == [1 << 14, 0]
    assert [value for addr, value in pins if addr == RCC_AHB4ENR] == [0x10, 0x12, 0x1A]
    assert [value for addr, value in pins if addr == GPIOB+0x20] == [0x900, 0xA000900, 0xA000000, 0]
    assert [value for addr, value in pins if addr == GPIOB] == [0x20, 0x2020, 0x2030, 0x3030]
    assert [value for addr, value in pins if addr == GPIOE+0x20] == [0x900, 0]
    assert [value for addr, value in pins if addr == GPIOD+0x24] == [
        0x9000, 0x99000, 0x999000, 0x990000, 0x900000, 0]


def main():
    module = backend()
    rtl = ensure_compact_rtl(module, 'ARMV7EM', 'VFPV3_D16')
    for profile in ('debug', 'release'):
        output = ROOT/'build'/'mini-h743-pascal'/'qspi-probe'/profile
        cfg = {'name': 'qspi_probe', 'target': 'STM32H743VI', 'root': ROOT,
               'source': ROOT/'tests'/'fixtures'/'mini_h743_pascal'/'QSPIProbe.pp', 'output': output,
               'compiler': ROOT/'fpc-arm'/'source'/'compiler'/'ppcrossarm.exe',
               'rtl': rtl, 'fpu': 'VFPV3_D16',
               'unitPaths': [STM32CUBE, EXAMPLES/'02-ExtMem_Boot'/'arm-pascal']}
        with module.project_lock(output):
            build(cfg, profile, module)
        verify(output)
        print(f'{profile}: QSPI command, byte FIFO, status polling, XIP, abort and timeout passed', flush=True)


if __name__ == '__main__':
    main()
