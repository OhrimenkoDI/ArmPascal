"""Exercise the W25Q64 boot driver on the Cortex-M7 MMIO test harness."""
import re
import struct

from check_mini_h743_qspi import (
    EXAMPLES, FLASH, QSPI, RAM, ROOT, STM32CUBE, UC_ARCH_ARM, UC_ARM_REG_SP,
    UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7, UC_HOOK_CODE, UC_HOOK_MEM_READ,
    UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB, Uc, backend,
    build, ensure_compact_rtl,
)


def verify(output, device_id, allow_128):
    image = (output/'w25qxx_probe.bin').read_bytes()
    symbols = {name: int(address, 16) for address, name in re.findall(
        r'^([0-9a-f]{8}) [TtBbDd] (\S+)$',
        (output/'w25qxx_probe.symbols.txt').read_text(encoding='ascii'), re.M)}
    tick = symbols['U_$STM32H7XX_HAL_$$_UWTICK']
    init = symbols['STM32H7XX_HAL_$$_HAL_INIT$$LONGWORD']
    stack, reset = struct.unpack_from('<II', image)
    m7 = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    m7.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for base, size in [(FLASH, 0x200000), (RAM, 0x80000), (QSPI, 0x1000),
                       (0xE000E000, 0x2000), (0x58020000, 0x2000), (0x58024000, 0x1000)]:
        m7.mem_map(base, size)
    m7.mem_write(FLASH, image)
    m7.reg_write(UC_ARM_REG_SP, stack)
    m7.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    received = iter([0xEF, device_id, 0, 0, 0, 0, 0, 0, 2, 0, 0xAA, 0x5A, 0x55, 0x12])
    commands = []
    transfers = []
    addressed = []

    def mmio(cpu, access, addr, size, value, _):
        offset = addr-QSPI
        assert size == (1 if offset == 0x20 else 4), (offset, size)
        if access == UC_MEM_READ:
            if offset == 0x20:
                cpu.mem_write(addr, bytes([next(received)]))
            return
        if offset == 0x20:
            transfers.append((commands[-1] & 255, value))
        if offset == 0x18:
            addressed.append((commands[-1] & 255, value))
        if offset == 0x14:
            commands.append(value)
            mode = (value >> 26) & 3
            cpu.mem_write(QSPI+8, struct.pack('<I', [6, 6, 8, 32][mode]))

    def advance(cpu, access, addr, size, value, _):
        counter, = struct.unpack('<I', cpu.mem_read(tick, 4))
        cpu.mem_write(tick, struct.pack('<I', counter + 1))

    def halt(cpu, pc, width, _):
        if pc == init:
            cpu.mem_write(symbols['W25QxxProbeAllow128'], bytes([allow_128]))
        elif pc == symbols['_haltproc']:
            cpu.emu_stop()

    m7.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, mmio, begin=QSPI, end=QSPI+0x34)
    m7.hook_add(UC_HOOK_MEM_READ, advance, begin=tick, end=tick+3)
    m7.hook_add(UC_HOOK_CODE, halt)
    m7.emu_start(reset, 0, count=2_000_000)
    values = struct.unpack('<13I', m7.mem_read(symbols['W25QxxProbeResult'], 52))
    chip_id = 0xEF00 | device_id
    if device_id == 0x17 and not allow_128:
        assert values[:2] == (1, chip_id) and values[11] == 0x800000, values
        assert not transfers
        return
    capacity = 0x1000000 if device_id == 0x17 else 0x800000
    assert values == (0, chip_id, 2, 0, 0, 0, 0, 0x555AAA, 1, 1, 0, capacity, 0), values
    registers = struct.unpack('<I', m7.mem_read(QSPI+4, 4))[0]
    assert (registers >> 16) & 31 == capacity.bit_length() - 2
    assert addressed[-1][1] == capacity - 1
    assert [(v & 255, (v >> 8) & 3) for v in commands[:6]] == [
        (0x66, 3), (0x99, 3), (0x66, 1), (0x99, 1), (0x90, 1), (0x90, 1)]
    enter = next(i for i, value in enumerate(commands) if value & 255 == 0x38)
    assert commands[enter] >> 8 & 3 == 1 and commands[enter+1] >> 8 & 3 == 3
    assert transfers == [(0x31, 2), (0xC0, 0x30), (0x02, 0xAA), (0x02, 0x5A), (0x02, 0x55)]
    assert [a for op, a in addressed if op in (0x20, 0x02)] == [0x1000, 0x10FF, 0x1100]
    assert commands[-1] & 255 == 0xED and commands[-1] & (1 << 31)
    assert commands[-1] >> 26 & 3 == 3 and commands[-1] >> 18 & 31 == 4
    assert m7.mem_read(QSPI+0x1C, 4) == struct.pack('<I', 0xEF)


def main():
    module = backend()
    rtl = ensure_compact_rtl(module, 'ARMV7EM', 'VFPV3_D16')
    for profile in ('debug', 'release'):
        output = ROOT/'build'/'mini-h743-pascal'/'w25qxx-probe'/profile
        cfg = {'name': 'w25qxx_probe', 'target': 'STM32H743VI', 'root': ROOT,
               'source': ROOT/'tests'/'fixtures'/'mini_h743_pascal'/'W25QxxProbe.pp', 'output': output,
               'compiler': ROOT/'fpc-arm'/'source'/'compiler'/'ppcrossarm.exe',
               'rtl': rtl, 'fpu': 'VFPV3_D16',
               'unitPaths': [STM32CUBE, EXAMPLES/'02-ExtMem_Boot'/'arm-pascal']}
        with module.project_lock(output):
            build(cfg, profile, module)
        verify(output, 0x16, False)
        verify(output, 0x17, False)
        verify(output, 0x17, True)
        print(f'{profile}: W25Q64/128 QPI, erase, page splitting, device bounds and DTR XIP passed')


if __name__ == '__main__':
    main()
