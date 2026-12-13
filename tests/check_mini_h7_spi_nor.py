"""Check SPI1 NOR transactions executed by the native Cortex-M7 firmware."""
import re
import struct

from check_mini_h743_qspi import (
    FLASH, GPIOD, RAM, ROOT, STM32CUBE, UC_ARCH_ARM, UC_ARM_REG_SP, UC_ARM_REG_XPSR,
    UC_CPU_ARM_CORTEX_M7, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ,
    UC_MODE_MCLASS, UC_MODE_THUMB, Uc, backend, build, ensure_compact_rtl,
)


SPI, RCC = 0x40013000, 0x58024400
CHIP_SELECT = 1 << 6


def verify(output):
    image = (output/'w25q_spi_probe.bin').read_bytes()
    symbol_text = (output/'w25q_spi_probe.symbols.txt').read_text(encoding='ascii')
    symbols = {name: int(address, 16) for address, name in re.findall(
        r'^([0-9a-f]{8}) [TtBbDd] (\S+)$', symbol_text, re.M)}
    tick = symbols['U_$STM32H7XX_HAL_$$_UWTICK']
    stack, reset = struct.unpack_from('<II', image)
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for location, size in [(FLASH, 0x200000), (RAM, 0x80000), (SPI, 0x1000),
                           (0xE000E000, 0x2000), (0x58020000, 0x2000), (0x58024000, 0x1000)]:
        cpu.mem_map(location, size)
    cpu.mem_write(FLASH, image)
    cpu.reg_write(UC_ARM_REG_SP, stack)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)

    registers = {}
    transfers = []
    memory = {}
    selected, out, incoming, write_latch = False, bytearray(), None, False
    timeout, busy_reads, frames, resets = False, 0, 0, 0

    def put(address, value, fmt='<I'):
        cpu.mem_write(address, struct.pack(fmt, value))

    def spi_mmio(machine, access, addr, size, value, _):
        nonlocal incoming, frames, busy_reads
        offset = addr-SPI
        assert size == (1 if offset in (0x20, 0x30) else 4), (offset, size)
        if access == UC_MEM_READ:
            if offset == 0x14:
                flags = 0
                if selected and not timeout:
                    flags = 2 if len(out) < frames else 8
                    if incoming is not None:
                        flags |= 1
                put(addr, flags)
            elif offset == 0x30:
                assert incoming is not None
                put(addr, incoming, '<B')
                incoming = None
            return
        registers[addr] = value
        if offset == 4:
            assert not selected
            frames = value
        elif offset == 0 and value & (1 << 9):
            assert selected and value & ((1 << 12) | 1) == (1 << 12) | 1
        elif offset == 0x20:
            assert selected and incoming is None and not timeout and len(out) < frames
            out.append(value)
            incoming = 0xFF
            if out[0] == 0x9F and len(out) >= 2:
                incoming = [0xEF, 0x40, 0x18][len(out)-2]
            elif out[0] == 5 and len(out) == 2:
                incoming = (2 if write_latch else 0) | (1 if busy_reads else 0)
                busy_reads = max(0, busy_reads-1)
            elif out[0] == 3 and len(out) > 4:
                address = int.from_bytes(out[1:4], 'big') + len(out)-5
                incoming = memory.get(address, 0xFF)

    def chip_select(machine, access, addr, size, value, _):
        nonlocal busy_reads, selected, write_latch, timeout
        assert size == 4
        if value == CHIP_SELECT << 16:
            assert not selected
            selected = True
            out.clear()
            return
        assert value == CHIP_SELECT
        if not selected:
            return
        selected = False
        if timeout:
            assert not out
            return
        assert len(out) == frames and incoming is None
        transfers.append(bytes(out))
        if out[0] == 6:
            assert not busy_reads
            write_latch = True
        elif out[0] in (2, 0x20):
            assert write_latch
            write_latch = False
            busy_reads = 1
            address = int.from_bytes(out[1:4], 'big')
            if out[0] == 2:
                assert (address & 255) + len(out) - 4 <= 256
                for offset, byte in enumerate(out[4:]):
                    memory[address+offset] = byte
        elif out[0] == 3 and out[1:4] == b'\xff\xff\xff':
            timeout = True

    def reset_register(machine, access, addr, size, value, _):
        nonlocal resets
        assert size == 4
        if value & (1 << 12):
            assert not selected
            resets += 1

    def advance(machine, access, addr, size, value, _):
        counter, = struct.unpack('<I', cpu.mem_read(tick, 4))
        put(tick, counter+1)

    def halt(machine, pc, width, _):
        if pc == symbols['_haltproc']:
            cpu.emu_stop()

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, spi_mmio, begin=SPI, end=SPI+0x34)
    cpu.hook_add(UC_HOOK_MEM_WRITE, chip_select, begin=GPIOD+0x18, end=GPIOD+0x1B)
    cpu.hook_add(UC_HOOK_MEM_WRITE, reset_register, begin=RCC+0x98, end=RCC+0x9B)
    cpu.hook_add(UC_HOOK_MEM_READ, advance, begin=tick, end=tick+3)
    cpu.hook_add(UC_HOOK_CODE, halt)
    cpu.emu_start(reset, 0, count=2_000_000)
    results = struct.unpack('<10I', cpu.mem_read(symbols['W25QSpiProbeResult'], 40))
    assert results == (0, 0x1000000, 0, 0, 0, 0x563412, 1, 1, 0, 3), results
    assert not selected and resets == 2
    assert registers[SPI+8] == 0x10000007 and registers[SPI+12] == 0x84400000
    assert transfers[:3] == [b'\x66', b'\x99', b'\x9f\xff\xff\xff']
    assert [t for t in transfers if t[0] in (2, 3, 0x20)] == [
        b'\x20\x00\x10\x00', b'\x02\x00\x10\xff\x12', b'\x02\x00\x11\x00\x34\x56',
        b'\x03\x00\x10\xff\xff\xff\xff', b'\x03\xff\xff\xff\xff',
    ]


def main():
    module = backend()
    rtl = ensure_compact_rtl(module, 'ARMV7EM', 'VFPV3_D16')
    for target in ('STM32H743VI', 'STM32H750VB'):
        for profile in ('debug', 'release'):
            output = ROOT/'build'/'mini-h7-spi-nor-test'/target/profile
            cfg = {'name': 'w25q_spi_probe', 'target': target, 'root': ROOT,
                   'source': ROOT/'tests'/'fixtures'/'mini_h743_pascal'/'W25QSpiProbe.pp',
                   'output': output, 'compiler': ROOT/'fpc-arm'/'source'/'compiler'/'ppcrossarm.exe',
                   'rtl': rtl, 'fpu': 'VFPV3_D16', 'unitPaths': [STM32CUBE]}
            with module.project_lock(output):
                build(cfg, profile, module)
            verify(output)
            print(f'{target}/{profile}: SPI1 NOR command framing, page limits and timeout recovery passed')


if __name__ == '__main__':
    main()
