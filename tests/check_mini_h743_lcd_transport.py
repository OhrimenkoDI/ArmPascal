"""Verify the MiniSTM32H743 LCD transport using Debug and Release ARM images."""
import argparse
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tools'), str(ROOT/'tmp'/'testdeps')]
from apc import backend
from build_mini_h743_pascal import EXAMPLES, STM32CUBE
from compat.armbuild import build
from compat.rtl import ensure_compact_rtl
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_CPU_ARM_CORTEX_M7, UC_ARM_REG_LR, UC_ARM_REG_PC
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR

FLASH, RAM = 0x08000000, 0x24000000
TIM1, SPI4 = 0x40010000, 0x40013400
GPIOE, RCC = 0x58021000, 0x58024400


def verify(output, reference=False):
    name = 'c-reference' if reference else 'lcd_transport_probe'
    image = (output/(name+'.bin')).read_bytes()
    text = (output/(name+'.symbols.txt')).read_text(encoding='ascii')
    symbols = {name: int(address, 16) for address, name in re.findall(
        r'^([0-9a-f]{8})(?: [0-9a-f]+)? [TtBbDd] (\S+)$', text, re.M)}
    tick = symbols['uwTick' if reference else 'U_$STM32H7XX_HAL_$$_UWTICK']
    stack, reset = struct.unpack_from('<II', image)
    halt = RAM + 0x7C000 if reference else symbols['_haltproc']
    m7 = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    m7.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for base, size in [(FLASH, 0x200000), (RAM, 0x80000), (TIM1, 0x4000),
                       (GPIOE, 0x1000), (RCC & ~0xFFF, 0x1000), (0xE000E000, 0x2000)]:
        m7.mem_map(base, size)
    m7.mem_write(FLASH, image)
    m7.reg_write(UC_ARM_REG_SP, stack)
    m7.reg_write(UC_ARM_REG_XPSR, 1 << 24)

    def get(address):
        return struct.unpack('<I', m7.mem_read(address, 4))[0]

    def put(address, value):
        m7.mem_write(address, struct.pack('<I', value))

    original_mux = 0x04570000
    put(RCC+0x50, original_mux)
    # Keep an adjacent channel configured while cleaning channel 2 settings.
    put(TIM1+0x18, 0x010047A5)
    put(TIM1+0x20, 0x0000003B)
    put(TIM1+0x04, 0x00F00C70)
    put(TIM1+0x08, 0x80)
    frames = []
    incoming = bytes([0x12, 0x34, 0x9E])
    writes = []
    halted = []
    entry_points = {}
    for api in ('HAL_SPI_Transmit', 'HAL_SPI_Receive'):
        entry, = [address for name, address in symbols.items()
                  if name == api or f'_$$_{api.upper()}$' in name]
        entry_points[entry] = api
    counts = {}
    measured = None

    def spi_mmio(machine, access, addr, size, value, _):
        offset = addr-SPI4
        if offset == 0x30 and reference:
            assert size in (1, 2), size
        else:
            assert size == (1 if offset in (0x20, 0x30) else 4), (offset, size)
        if access == UC_MEM_READ:
            if offset == 0x14:
                status = 0
                if frames:
                    frame = frames[-1]
                    if not frame['closed'] and len(frames) == 5:
                        status = 0x200  # MODF
                    elif not frame['closed'] and len(frames) != 3:
                        if frame['transmit']:
                            status = 2 if len(frame['bytes']) < frame['size'] else 8
                        else:
                            remaining = frame['size'] - len(frame['bytes'])
                            status = remaining << 13 if remaining else 8
                put(addr, status)
            elif offset == 0x30:
                frame = frames[-1]
                assert not frame['transmit'] and not frame['closed']
                index = len(frame['bytes'])
                data = incoming[index:index+size]
                assert len(data) == size
                frame['bytes'].extend(data)
                machine.mem_write(addr, data)
            return
        writes.append((addr, value))
        if offset == 0 and value & 0x200 and not get(addr) & 0x200:
            assert value & 1 and get(addr) & 1
            frames.append(dict(size=get(SPI4+4) & 0xFFFF, transmit=bool(value & 0x800),
                               closed=False, bytes=[]))
        elif offset == 0x20:
            assert frames[-1]['transmit'] and not frames[-1]['closed']
            frames[-1]['bytes'].append(value)
        elif offset == 0 and get(addr) & 0x200 and not value & 1:
            frames[-1]['closed'] = True

    def board_mmio(machine, access, addr, size, value, _):
        assert size == 4
        writes.append((addr, value))

    def clear_start(machine, address, width, _):
        nonlocal measured
        if measured is not None:
            api, return_pc, count = measured
            if address == return_pc:
                counts[api] = count
                measured = None
            else:
                measured = api, return_pc, count + 1
        if address in entry_points and entry_points[address] not in counts:
            measured = entry_points[address], machine.reg_read(UC_ARM_REG_LR) & ~1, 1
        # CSTART is hardware-cleared when SPE is cleared.
        cr1 = get(SPI4)
        if cr1 & 0x200 and not cr1 & 1:
            put(SPI4, cr1 & ~0x200)
        if reference and address == symbols['Error_Handler']:
            raise AssertionError('C reference entered Error_Handler')
        if address == halt:
            halted.append(address)
            machine.emu_stop()

    def advance(machine, access, addr, size, value, _):
        put(tick, get(tick) + 1)

    m7.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, spi_mmio, begin=SPI4, end=SPI4+0x34)
    for begin, end in [(TIM1, TIM1+0x44), (GPIOE, GPIOE+0x24), (RCC, RCC+0xF0)]:
        m7.hook_add(UC_HOOK_MEM_WRITE, board_mmio, begin=begin, end=end)
    m7.hook_add(UC_HOOK_MEM_READ, advance, begin=tick, end=tick+3)
    m7.hook_add(UC_HOOK_CODE, clear_start)
    def at(address):
        return [value for addr, value in writes if addr == address]

    if reference:
        def call(function, *args):
            halted.clear()
            m7.reg_write(UC_ARM_REG_LR, halt | 1)
            for register, value in zip(
                    (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args):
                m7.reg_write(register, value)
            m7.emu_start(symbols[function] | 1, 0, count=200_000)
            assert halted, (function, hex(m7.reg_read(UC_ARM_REG_PC)))
            return m7.reg_read(UC_ARM_REG_R0)

        data = RAM + 0x70000
        m7.mem_write(data, b'\xA5\x00\xFF\x39\xED\x00\x00\x00\xBA')
        call('MX_SPI4_Init')
        call('MX_TIM1_Init')
        assert call('HAL_TIMEx_PWMN_Start', symbols['htim1'], 4) == 0
        assert call('HAL_SPI_Transmit', symbols['hspi4'], data, 4, 100) == 0
        assert call('HAL_SPI_Receive', symbols['hspi4'], data+5, 3, 100) == 0
        assert bytes(m7.mem_read(data+4, 5)) == b'\xED'+incoming+b'\xBA'
    else:
        m7.emu_start(reset, 0, count=1_000_000)
        assert halted, (hex(m7.reg_read(UC_ARM_REG_PC)), frames)

    assert at(RCC+0x50)[0] == original_mux & ~0x70000
    assert at(RCC+0xF0)[:2] == [0x2000, 0x2001]
    assert writes.index((RCC+0x50, original_mux & ~0x70000)) < writes.index((RCC+0xF0, 0x2000))
    assert at(SPI4+0x0C)[0] == 0x44460000 and at(SPI4+0x08)[0] == 0x20000007
    assert get(GPIOE) & 0x33300000 == (2 << 20) | (2 << 24) | (2 << 28)
    assert get(GPIOE+0x24) == 0x05050100
    assert at(GPIOE+8)[1] == (2 << 24) | (2 << 28)
    assert at(TIM1+0x2C) == [999] and at(TIM1+0x28) == [11]
    assert at(TIM1+0x30) == [0] and at(TIM1+0x14) == [1]
    assert get(TIM1+0x18) == 0x68A5 and get(TIM1+0x20) == 0xCB
    assert at(TIM1+0x44) == [0x02002000, 0x0200A000]
    assert writes.index((TIM1+0x20, 0xCB)) < writes.index((TIM1+0x44, 0x0200A000))
    assert writes.index((TIM1+0x44, 0x0200A000)) < writes.index((TIM1, 1))
    expected_frames = [(4, True, [0xA5, 0, 0xFF, 0x39], True), (3, False, list(incoming), True)]
    if reference:
        assert get(GPIOE+8) == (2 << 24) | (2 << 28)
    else:
        expected_frames += [(1, True, [], True), (1, True, [0x39], True),
                            (1, True, [], True)]
    assert [(row['size'], row['transmit'], row['bytes'], row['closed'])
            for row in frames] == expected_frames
    assert set(counts) == {'HAL_SPI_Transmit', 'HAL_SPI_Receive'}
    if reference:
        return counts

    values = struct.unpack('<20I', m7.mem_read(symbols['LCDTransportProbeResult'], 80))
    expected = (0, 0, 0, 0, 735, 1, 1, 0, 0, 0x9E3412ED, 0xBA,
                1, 0x100, 0, 1, 1, 0, 0, 1, 0x400)
    assert values == expected, values
    assert at(RCC+0x50) == [original_mux & ~0x70000]*2
    assert at(RCC+0xF0) == [0x2000, 0x2001, 1, 0x2001]
    assert at(SPI4+0x0C) == [0x44460000]*2
    assert at(SPI4+0x08) == [0x20000007]*7
    assert at(SPI4+0x18) == [0x18]*5 + [0x200]
    assert get(GPIOE+8) == (1 << 24) | (1 << 28)
    assert at(TIM1+0x38) == [0, 735]
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compare-c', action='store_true',
                        help='also run the base 03-LCD_Test C reference from build/mini-h743')
    args = parser.parse_args()
    module = backend()
    rtl = ensure_compact_rtl(module, 'ARMV7EM', 'VFPV3_D16')
    for profile in ('debug', 'release'):
        output = ROOT/'build/mini-h743-pascal/lcd-transport-probe'/profile
        cfg = {'name': 'lcd_transport_probe', 'target': 'STM32H743VI', 'root': ROOT,
               'source': ROOT/'tests/fixtures/mini_h743_pascal/LCDTransportProbe.pp', 'output': output,
               'compiler': ROOT/'fpc-arm/source/compiler/ppcrossarm.exe',
               'rtl': rtl, 'fpu': 'VFPV3_D16', 'unitPaths': [STM32CUBE, EXAMPLES/'arm-pascal-common']}
        with module.project_lock(output):
            build(cfg, profile, module)
        pascal_counts = verify(output)
        print(f'{profile}: SPI4 clocks, transfers, timeout/retry, MODF and TIM1 PWM passed', flush=True)
        if args.compare_c:
            reference = ROOT/'build/mini-h743/03-LCD_Test/03-LCD_Test'/profile
            c_counts = verify(reference, reference=True)
            print(f'{profile}: C reference matches SPI4/TIM1 setup and transfer bytes', flush=True)
            for name in pascal_counts:
                print(f'  {name}: {c_counts[name]} C / {pascal_counts[name]} Pascal ARM instructions')


if __name__ == '__main__':
    main()
