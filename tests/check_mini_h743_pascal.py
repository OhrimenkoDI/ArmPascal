"""Exercise the native GPIO image with a Cortex-M7 register model."""
import json
from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'tools'), str(ROOT/'tmp'/'testdeps')]
from build_mini_h743_pascal import build
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_CPU_ARM_CORTEX_M7, UC_ARM_REG_SP, UC_ARM_REG_LR
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_XPSR

RAM = 0x24000000
RCC, PWR, GPIOE, RNG = 0x58024400, 0x58024800, 0x58021000, 0x48021800
TICK_LOAD, TICK_VAL, TICK_CTRL = 0xE000E014, 0xE000E018, 0xE000E010
SAMPLES = [0, 1, 599, 600, 601, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF]


def verify(output, power=False, flash_test=False, h750=False):
    data = (output/'arm_pascal.bin').read_bytes()
    text = (output/'arm_pascal.symbols.txt').read_text(encoding='ascii')
    symbols = {name: int(address, 16) for address, name in re.findall(
        r'^([0-9a-f]{8}) [TtBbDd] (\S+)$', text, re.M)}
    if flash_test:
        for symbol in ('VerifyState', 'TC_$P$MAIN_$$_FLASHWORD'):
            assert symbols[symbol] % 8 == 0, (symbol, hex(symbols[symbol]))
    flash = symbols['g_vectors']
    tick = symbols['U_$STM32H7XX_HAL_$$_UWTICK']
    delay_entry, = [address for name, address in symbols.items() if '_$$_HAL_DELAY$' in name]
    random_entry = next((address for name, address in symbols.items()
                         if '_$$_HAL_RNG_GENERATERANDOMNUMBER$' in name), None)
    if power:
        code = (output/'arm_pascal.disasm.txt').read_text(encoding='ascii')
        wfi, = re.findall(r'(?m)^\s*([0-9a-f]+):\s+\S+(?:\s+[0-9a-f]{4})?\s+wfi(?:\.w)?\s*$', code)
        sleep_at = int(wfi, 16)
    stack, reset = struct.unpack_from('<II', data)
    vector, = struct.unpack_from('<I', data, 15*4)
    assert vector == (symbols['APC_ENTRY_15'] | 1)

    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for address, size in [(flash, 0x200000), (RAM, 0x80000), (0x58000000, 0x30000),
                          (0x48021000, 0x1000), (0x52002000, 0x1000),
                          (0x5C001000, 0x1000), (0xE000E000, 0x2000)]:
        cpu.mem_map(address, size)
    cpu.mem_write(flash, data)
    cpu.reg_write(UC_ARM_REG_SP, stack)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)

    def value(address):
        return int.from_bytes(cpu.mem_read(address, 4), 'little')

    def put(address, data):
        cpu.mem_write(address, struct.pack('<I', data))

    put(PWR + 4, 0x2000)
    put(PWR + 0x0C, 6)
    put(PWR + 0x18, 0x2000)
    put(0x5C001000, 0x20030450)
    put(0xE000ED80, (127 << 13) | (3 << 3))
    gpio, cache, loads, delays, dr_reads, tick_reads = [], [], [], [], [], []
    gpio_initial = [(GPIOE + offset, 0xAAAAAAAA) for offset in (0, 4, 8, 12)]
    for address, data in gpio_initial:
        put(address, data)
    if power:
        put(PWR+0x10, 0x40)
        put(PWR+0x24, 8)
        put(PWR+0x28, 8 | (1 << 7))
        put(RCC+0xD0, 7 << 22)
    waiting = False
    done = False
    wake, clock_writes, sectors, keys = [], [], [], []
    flash_base, flash_end = 0x08040000, 0x080E0000
    pattern = (0x05060708, 0x01020304, 0x15161718, 0x11121314,
               0x25262728, 0x21222324, 0x35363738, 0x31323334)
    if flash_test:
        put(0x5200200C, 1)
    programmed = 0

    def registers(machine, access, addr, size, data, _):
        nonlocal programmed
        if access == UC_MEM_READ:
            if addr == RCC:
                status = value(addr) & ~0x02022004
                status |= (4 if status & 1 else 0) | (0x2000 if status & 0x1000 else 0)
                status |= 0x20000 if status & 0x10000 else 0
                put(addr, status | (0x02000000 if status & 0x01000000 else 0))
            elif addr == RCC + 0x10:
                control = value(addr)
                put(addr, (control & ~0x38) | ((control & 7) << 3))
            elif addr == RNG + 4:
                put(addr, 1 if value(RNG) & 4 else 0)
            elif addr == RNG + 8:
                assert size == 4 and len(dr_reads) < len(SAMPLES)
                put(addr, SAMPLES[len(dr_reads)])
                dr_reads.append(SAMPLES[len(dr_reads)])
            elif addr == GPIOE + 0x14:
                gpio.append(('read', size, value(addr)))
            elif flash_test and addr == 0x5200200C:
                # Hardware clears START when the modeled erase has completed.
                put(addr, value(addr) & ~0x80)
            return
        if addr == GPIOE + 0x18:
            gpio.append(('write', size, data))
            put(GPIOE + 0x14, (value(GPIOE + 0x14) | (data & 0xFFFF)) & ~(data >> 16))
        elif addr == 0xE000EF60:
            cache.append((size, data))
        elif addr == TICK_LOAD:
            loads.append((size, data))
        if power and addr in (PWR+0x20, PWR+0x28, 0x58000090):
            wake.append((addr, size, data))
            if addr == PWR+0x20:
                put(PWR+0x24, value(PWR+0x24) & ~data)
        if power and addr in (RCC+0x10, 0x52002000):
            clock_writes.append((addr, data))
        if power and addr == PWR+0x10 and data & (1 << 9):
            # Keep the fake flag side effect on the next access.
            put(PWR+0x10, data & ~0x40)
        if flash_test and addr == 0x52002004:
            keys.append((size, data))
            if keys == [(4, 0x45670123), (4, 0xCDEF89AB)]:
                put(0x5200200C, value(0x5200200C) & ~1)
        if flash_test and addr == 0x5200200C and data & 0x80:
            assert size == 4 and data & 0x34 == 0x24 and not data & 1
            sector = (data >> 8) & 7
            assert sector in range(2, 7)
            sectors.append(sector)
            cpu.mem_write(flash+(sector << 17), b'\xFF' * 0x20000)
            put(0x52002010, 0x10000)
        if flash_test and addr == 0x52002014:
            put(0x52002010, value(0x52002010) & ~data)
        if flash_test and flash_base <= addr < flash_end:
            assert size == 4 and addr == flash_base+programmed*4
            assert value(0x5200200C) & 3 == 2 and data == pattern[programmed % 8]
            programmed += 1
            if programmed % 8 == 0:
                put(0x52002010, 0x10000)

    def timebase(machine, access, addr, size, data, _):
        if waiting and access == UC_MEM_READ:
            assert size == 4
            tick_reads[-1] += 1
            put(addr, (value(addr) + 1) & 0xFFFFFFFF)

    def instructions(machine, pc, width, _):
        nonlocal waiting, done
        if power and pc == sleep_at:
            done = True
            waiting = False
            machine.emu_stop()
        elif pc == delay_entry:
            if flash_test:
                done = True
                delays.append(machine.reg_read(UC_ARM_REG_R0))
                machine.emu_stop()
                return
            waiting = True
            tick_reads.append(0)
            delays.append(machine.reg_read(UC_ARM_REG_R0))
        elif pc == random_entry:
            waiting = False
            if len(delays) == len(SAMPLES):
                machine.emu_stop()

    for begin, end in [(RNG, RNG+11), (GPIOE, GPIOE+0x24), (RCC, RCC+0xF8),
                       (0xE000E000, 0xE000EFFF), (PWR, PWR+0x2B),
                       (0x58000090, 0x58000093), (0x52002000, 0x52002017),
                       (flash_base, flash_end-1) if flash_test else (0x52003000, 0x52003003)]:
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, registers, begin=begin, end=end)
    cpu.hook_add(UC_HOOK_MEM_READ, timebase, begin=tick, end=tick+3)
    cpu.hook_add(UC_HOOK_CODE, instructions)
    cpu.emu_start(reset, 0, count=20_000_000 if flash_test else 2_000_000)

    if flash_test:
        assert done and delays == [2999], (done, delays, sectors, programmed)
        assert keys == [(4, 0x45670123), (4, 0xCDEF89AB)] and sectors == list(range(2, 7))
        assert programmed == (flash_end - flash_base) // 4
        assert value(symbols['VerifyState']+8) == 0
        assert value(0x5200200C) & 3 == 1
        return {'sectorSequence': sectors, 'programWrites': programmed,
                'firstSuccessDelayMs': delays[0], 'bytesVerified': flash_end-flash_base}

    if power:
        assert done, (delays, loads, wake, clock_writes)
        assert loads == [(4, 63999), (4, 239999)], loads
        assert delays == [499,199,9,249,9,249,249,249,249,249], delays
        assert tick_reads == [delay+2 for delay in delays], tick_reads
        assert value(GPIOE) == 0xFFFFFF7F and value(0x58020000) == 0xC3FFFFFF
        assert value(0x58020800) == 0x0FFFFFFF
        assert value(RCC+0x18) == 8 and value(RCC+0x1C) == value(RCC+0x20) == 0
        assert value(RCC+0x30) == 0x0101025F and value(RCC+0x28) & 0x3F3 == 0x52
        assert clock_writes[0] == (0x52002000, 1)
        assert clock_writes[1][0] == RCC+0x10
        # WKUP4 disable, clear, configure polarity and pull, EXTI58, clear.
        assert wake == [(PWR+0x28, 4, 0x80), (PWR+0x20, 4, 8),
                        (PWR+0x28, 4, 0x800888), (0x58000090, 4, 1 << 26),
                        (PWR+0x20, 4, 8)], wake
        assert value(PWR+0x10) & 7 == 7 and value(0xE000ED10) & 4
        return {'delayMs': delays, 'systickReloads': loads, 'wakeWrites': wake,
                'clockWrites': clock_writes, 'reachedStandbyInstruction': done}

    assert dr_reads == SAMPLES and delays == [sample % 600 for sample in SAMPLES], (dr_reads, delays)
    assert tick_reads == [delay+2 for delay in delays], tick_reads
    expected = [('write', 4, 8 << 16)]
    for index in range(len(SAMPLES)):
        state = 0 if index % 2 == 0 else 8
        expected += [('read', 4, state), ('write', 4, (state << 16) or (8 ^ state))]
    assert gpio == expected, gpio
    assert value(GPIOE) == ((0xAAAAAAAA & ~(3 << 6)) | (1 << 6))
    assert value(GPIOE+4) == (0xAAAAAAAA & ~(1 << 3))
    assert value(GPIOE+8) == value(GPIOE+12) == (0xAAAAAAAA & ~(3 << 6))
    assert value(RCC+0xE0) & 0x95 == 0x95 and value(RCC+0xDC) & 0x40
    assert value(RCC+0x54) & 0x300 == 0
    assert value(RCC+0x18) == (0x48 if h750 else 0x940)
    assert value(RCC+0x1C) == 0x440 and value(RCC+0x20) == 0x40
    assert value(RCC+0x30) == (0x0100025F if h750 else 0x0101020B) and value(RCC+0x10) & 0x3F == 0x1B
    assert loads == [(4, 63999), (4, 239999 if h750 else 23999)]
    assert value(TICK_VAL) == 0 and value(TICK_CTRL) == 7
    assert value(0xE000ED08) == flash
    if flash == 0x90000000:
        assert stack == 0x2407FFF8 and stack & 0x2FF80000 == RAM
    assert len(cache) == 512 and cache[0] == (4, 0xC0000FE0) and cache[-1] == (4, 0)

    old_tick = value(tick)
    return_pc = symbols['_haltproc'] & ~1
    cpu.reg_write(UC_ARM_REG_SP, stack)
    cpu.reg_write(UC_ARM_REG_LR, return_pc | 1)
    cpu.emu_start(vector, return_pc, count=100)
    assert value(tick) == old_tick + 1
    assert cpu.reg_read(UC_ARM_REG_SP) == stack
    return {'samples': dr_reads, 'delayMs': delays, 'systickReloads': loads,
            'gpioAccesses': gpio, 'cacheInvalidations': len(cache), 'systickHandlerExecuted': True}


def main():
    report = {}
    for project, variant in [('01-GPIO', '01-GPIO'), ('01-GPIO', '01-GPIO-W25Qxx'),
                             ('09-PWR_Test', '09-PWR_Test'),
                             ('10-FLASH_EraseProgram', '10-FLASH_EraseProgram')]:
        for profile in ('debug', 'release'):
            output = ROOT/'build'/'mini-h743-pascal'/project/variant/profile
            result = build(project, variant, profile, output)
            link_map = (output/'arm_pascal.map').read_text(encoding='ascii', errors='replace')
            linked = [line for line in link_map.splitlines() if line.startswith('LOAD ')]
            assert linked and any('stm32h7xx_hal_pwr.o' in line for line in linked)
            assert not any(re.search(r'\.c\.o|\.a(?:\s|$)', line) for line in linked), linked
            checks = verify(output, power=project == '09-PWR_Test',
                            flash_test=project == '10-FLASH_EraseProgram')
            report[f'{variant}/{profile}'] = dict(checks, flashBytes=result['flashBytes'],
                                                  staticRamBytes=result['staticRamBytes'], linked=linked)
            print(f'{variant}/{profile}: ARM register access and arithmetic checks passed', flush=True)
    (ROOT/'build'/'mini-h743-pascal'/'machine.json').write_text(
        json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
