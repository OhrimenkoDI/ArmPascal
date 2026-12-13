"""Run the Pascal 02-ExtMem_Boot image to the XIP, ROM and fallback paths."""
import re
import struct

from check_mini_h743_pascal import (
    PWR, RAM, RCC, ROOT, TICK_CTRL, UC_ARCH_ARM, UC_ARM_REG_R0, UC_ARM_REG_SP,
    UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7, UC_HOOK_CODE, UC_HOOK_MEM_READ,
    UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB, Uc, build,
)


def verify(output, path):
    image = (output/'arm_pascal.bin').read_bytes()
    names = (output/'arm_pascal.symbols.txt').read_text(encoding='ascii')
    symbols = {name: int(address, 16) for address, name in re.findall(
        r'^([0-9a-f]{8}) [TtBbDd] (\S+)$', names, re.M)}
    tick = symbols['U_$STM32H7XX_HAL_$$_UWTICK']
    delay, = [address for name, address in symbols.items() if '_$$_HAL_DELAY$' in name]
    flash, xip, rom, qspi = 0x08000000, 0x90000000, 0x1FF09800, 0x52005000
    ccr, vtor, dc_clean = 0xE000ED14, 0xE000ED08, 0xE000EF74
    stack, reset = struct.unpack_from('<II', image)
    target_stack = 0x2407FFF8 if path != 'rom' else 0x20020000
    target_vector = rom if path == 'rom' else xip
    target_pc = target_vector + 0x100
    button_reads = 0
    reached = []
    clean_ops = []
    access_vector = []
    cfg_writes = []
    received = iter([0xEF, 0x16, 0, 0, 0, 0, 2, 0, 2, 0])
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for base, size in [(flash, 0x200000), (RAM, 0x80000), (0x58000000, 0x30000),
                       (0x52002000, 0x1000), (qspi, 0x1000), (0x5C001000, 0x1000),
                       (0xE000E000, 0x2000), (xip, 0x1000), (rom & ~0xFFF, 0x1000)]:
        cpu.mem_map(base, size)
    cpu.mem_write(flash, image)
    cpu.reg_write(UC_ARM_REG_SP, stack)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)

    def put(addr, data):
        cpu.mem_write(addr, struct.pack('<I', data))

    def get(addr):
        return struct.unpack('<I', cpu.mem_read(addr, 4))[0]

    put(target_vector, target_stack)
    put(target_vector + 4, target_pc | (path != 'fallback'))
    put(PWR + 4, 0x2000)
    put(PWR + 0x0C, 6)
    put(PWR + 0x18, 0x2000)
    put(0x5C001000, 0x20030450)
    put(0xE000ED80, (1 << 13) | (1 << 3))

    def registers(machine, access, addr, size, data, _):
        nonlocal button_reads
        if access == UC_MEM_READ:
            if addr == RCC:
                control = get(addr)
                put(addr, (control & ~0x02022004) | ((control & 1) << 2) |
                    ((control & 0x11000) << 1) | ((control & (1 << 24)) << 1))
            elif addr == RCC + 0x10:
                put(addr, (get(addr) & ~0x38) | ((get(addr) & 7) << 3))
            elif addr == RCC + 0x70:
                put(addr, (get(addr) & ~2) | ((get(addr) & 1) << 1))
            elif addr == 0x5800400C:
                put(addr, (get(addr) & ~0x60) | (0x40 if get(addr) & 0x80 else 0x20))
            elif addr == 0x58020810:
                put(addr, (1 << 13) if path == 'rom' and button_reads == 0 else 0)
                button_reads += 1
            elif addr == qspi + 0x20:
                assert size == 1
                cpu.mem_write(addr, bytes([next(received)]))
            elif xip <= addr < xip + 8:
                assert size == 4
                access_vector.append(addr)
            return
        if addr == qspi + 0x14:
            cfg_writes.append(data)
            put(qspi + 8, [6, 6, 8, 32][data >> 26 & 3])
        elif addr == qspi and data & 2:
            put(qspi + 8, 2)
        elif addr == dc_clean:
            assert size == 4
            clean_ops.append(data)

    def advance(machine, access, addr, size, data, _):
        put(tick, get(tick) + 1)

    def trace(machine, pc, width, _):
        if pc == symbols['BOARD_MAIN_$$_ERROR_HANDLER']:
            raise AssertionError(f'Boot entered Error_Handler ({path})')
        if pc == target_pc or (pc == delay and machine.reg_read(UC_ARM_REG_R0) == 500):
            reached.append(pc)
            machine.emu_stop()

    for begin, end in [(RCC, RCC+0x100), (0x58004000, 0x580040FF), (0x58020810, 0x58020813),
                       (qspi, qspi+0x34), (dc_clean, dc_clean+3), (xip, xip+7)]:
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, registers, begin=begin, end=end)
    cpu.hook_add(UC_HOOK_MEM_READ, advance, begin=tick, end=tick+3)
    cpu.hook_add(UC_HOOK_CODE, trace)
    cpu.emu_start(reset, 0, count=2_000_000)
    assert cfg_writes[-1] >> 26 & 3 == 3 and cfg_writes[-1] & 255 == 0xED
    if path == 'fallback':
        assert reached == [delay] and access_vector == [xip+4, xip]
        assert get(vtor) == flash and clean_ops == [] and get(TICK_CTRL) == 7
    else:
        assert reached == [target_pc] and cpu.reg_read(UC_ARM_REG_SP) == target_stack
        assert get(vtor) == target_vector and get(TICK_CTRL) == 0 and get(ccr) & 0x30000 == 0
        assert clean_ops == [0x40000020, 0x20, 0x40000000, 0]
        assert (get(qspi) & 1) == (path == 'xip')
        assert access_vector == ([xip+4, xip, xip+4, xip] if path == 'xip' else [])


def main():
    project = '02-ExtMem_Boot'
    for profile in ('debug', 'release'):
        output = ROOT/'build'/'mini-h743-pascal'/project/project/profile
        build(project, project, profile, output)
        links = [line for line in (output/'arm_pascal.map').read_text(
            encoding='ascii', errors='replace').splitlines() if line.startswith('LOAD ')]
        for unit in ('w25qxx_qspi', 'stm32h7xx_hal_qspi', 'stm32h7xx_hal_rtc', 'mini_boot'):
            assert any(line.endswith(f'{unit}.o') for line in links), unit
        assert not any(re.search(r'\.c\.o|\.a(?:\s|$)', line) for line in links), links
        for path in ('xip', 'rom', 'fallback'):
            verify(output, path)
        print(f'{profile}: XIP, ROM ISP, invalid vector fallback and Pascal link map passed')


if __name__ == '__main__':
    main()
