"""Run both pinned H743 clock adapters from Reset on a modeled RCC."""

import json
import struct
from shutil import copyfile

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7

import apc
from compat.corpus import sha, verify_snapshot
from compat.h743_legacy_clock import FIX, LIBRARY, TARGET
from compat.targets import get_target
from run_f767_goz_uart import read_symbols, store


WORK = apc.ROOT / 'build/h743-legacy-clock-startup'
NAME = 'H743ClockStartProbe'
RCC = 0x58024400
CR, CFGR, D1, D2, D3, SEL, PLL, DIV1, DIV2, CCIP = (
    RCC + n for n in (0, 0x10, 0x18, 0x1C, 0x20, 0x28, 0x2C, 0x30, 0x38, 0x4C))
PWR, FLASH = 0x58024818, 0x52002000
SUPPLY, ACTIVE = 0x5802480C, 0x58024804
MODE, MARKER = 0x24003000, 0x24003004
HSI, HSE, PLL1, PLL2 = 1, 1 << 16, 1 << 24, 1 << 26
SOURCE = '''program H743ClockStartProbe;
uses uSystemInit;
begin
  case System.PByte($24003000)^ of
    0: Clock_Fix_240MHz();
    1: Clock_Fix_400MHz();
    2: Clock_Fix_400MHz_();
  end;
  System.PByte($24003004)^:=$A7;
  while true do;
end.
'''


def observe(out, mode, failure, initial=0, *, image_name=NAME, stop_at=None, power_latched=False):
    image = (out / (image_name + '.bin')).read_bytes()
    target = get_target(TARGET)
    symbols = read_symbols(out / (image_name + '.symbols.txt'))
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for address, size in ((target.flash_base, target.flash_bytes), (target.ram_base, target.ram_bytes),
                          (0xE000E000, 0x2000), (RCC & ~0xFFF, 0x1000), (FLASH, 0x1000)):
        cpu.mem_map(address, size)
    cpu.mem_write(target.flash_base, image)
    stack, reset = struct.unpack_from('<II', image)
    cpu.reg_write(UC_ARM_REG_SP, stack)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    shadow = {CR: HSI | initial, CFGR: 0x00400000, PWR: 0, FLASH: 0x200,
              D1: 0, D2: 0, D3: 0, SEL: 0, PLL: 0, DIV1: 0, DIV2: 0, CCIP: 1 << 5}
    shadow.update({SUPPLY: 0x42 if power_latched else 0x46, ACTIVE: 0x4000})
    gpio, gpio_clock = 0x58021000, 0x580244E0
    if stop_at:
        cpu.mem_map(gpio, 0x1000)
        cpu.mem_map(0xE0001000, 0x1000)
        shadow.update({gpio: 0xFFFFFFFF, gpio+4: 0xFFFF, gpio+8: 0,
                       gpio+12: 0xFFFFFFFF, gpio+20: 0, gpio_clock: 0})
    for address, value in shadow.items():
        store(cpu, address, value)
    reads, writes = {}, []
    barriers, stops = [], []
    cfg_switch = 0

    def mmio(machine, access, addr, width, value, _context):
        nonlocal cfg_switch
        assert width == 4 and addr in shadow, (addr, width)
        if access != UC_MEM_READ:
            if addr in (SEL, PLL, DIV1, DIV2):
                assert shadow[CR] & (PLL1 | PLL2) == 0
            if addr == CR:
                value &= ~((1 << 2) | (1 << 17) | (1 << 25) | (1 << 27))
            if addr == CFGR:
                value &= ~(7 << 3)
                cfg_switch = 0
            if addr == PWR:
                value &= ~(1 << 13)
            shadow[addr] = value
            writes.append((addr, value))
            reads[addr] = 0
            return
        reads[addr] = reads.get(addr, 0) + 1
        value = shadow[addr]
        if addr == CR:
            if value & HSI:
                value |= 1 << 2
            if reads[addr] >= 2:
                for enable, name in ((HSE, 'hse'), (PLL1, 'pll1'), (PLL2, 'pll2')):
                    if value & enable and failure != name:
                        value |= enable << 1
        elif addr == CFGR:
            desired = value & 7
            if reads[addr] >= 2 and (desired == 0 or failure != 'switch'):
                cfg_switch = desired << 3
            value |= cfg_switch
        elif addr == ACTIVE and not shadow[SUPPLY] & 4 and reads[addr]>=2 and failure!='supply':
            value |= 1 << 13
        elif addr == PWR and reads[addr] >= 2 and failure != 'voltage':
            value |= 1 << 13
        store(machine, addr, value)

    def axi_ready(_machine, _access, _address, _width, _value, _context):
        assert not shadow[SUPPLY] & 4 and reads.get(ACTIVE,0)>=2 and failure!='supply'

    cpu.hook_add(UC_HOOK_MEM_WRITE,axi_ready,begin=target.ram_base,end=target.ram_base+7)

    def seed(machine, _address, _width, _context):
        machine.mem_write(MODE, bytes((mode,)))

    def reached(machine, _access, _address, width, value, _context):
        if (width, value) == (1, 0xA7):
            stops.append('program')
            machine.emu_stop()

    def halt(machine, _address, _width, _context):
        stops.append('halt')
        machine.emu_stop()

    def barrier(machine, address, width, _context):
        barriers.append(bytes(machine.mem_read(address, width)).hex())

    for start, end in ((RCC, PWR+3), (FLASH, FLASH+3)):
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, mmio, begin=start, end=end)
    if not stop_at:
        address = symbols['PASCALMAIN']
        cpu.hook_add(UC_HOOK_CODE, seed, begin=address, end=address)
        cpu.hook_add(UC_HOOK_MEM_WRITE, reached, begin=MARKER, end=MARKER)
    else:
        def entry(machine, _address, _width, _context):
            stops.append('program')
            machine.emu_stop()

        address = symbols[stop_at]
        cpu.hook_add(UC_HOOK_CODE, entry, begin=address, end=address)
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, mmio, begin=gpio, end=gpio+23)
    address = symbols['_haltproc']
    cpu.hook_add(UC_HOOK_CODE, halt, begin=address, end=address)
    address = symbols['MIKROCLOCKHSE25H743_$$_CLOCKBARRIER']
    cpu.hook_add(UC_HOOK_CODE, barrier, begin=address, end=address+4)
    cpu.emu_start(reset, 0, count=6_000_000 if failure=='supply' else 3_000_000)
    assert stops == (['halt'] if failure else ['program']), (mode, failure, stops, hex(cpu.reg_read(UC_ARM_REG_PC)))

    supply_writes = [(addr,value) for addr,value in writes if addr==SUPPLY]
    assert supply_writes == ([] if power_latched else [(SUPPLY,0x42)])
    if not failure:
        assert shadow[FLASH] == 0x224 and shadow[PWR] & 0xC000 == 0xC000
        assert shadow[D1] == 0x48 and shadow[D2] == 0x440 and shadow[D3] == 0x40
        assert cfg_switch == 0x18 and shadow[CFGR] & 0x00400000
        assert shadow[DIV1] == (0x0101025F if mode == 0 else 0x0101004F)
        assert shadow[SEL] == (0x5052 if mode == 2 else 0x52)
        assert shadow[PLL] == (0x210088 if mode == 2 else 0x10008)
        assert shadow[DIV2] == (0x0701024F if mode == 2 else 0)
        assert shadow[CCIP] == (0x10020 if mode == 2 else 0x20)
        assert barriers == ['bff34f8f', 'bff36f8f'] * 2
        addresses = [address for address, _ in writes]
        assert addresses.index(FLASH) < addresses.index(DIV1)
        assert addresses.index(PWR) < addresses.index(FLASH)
        assert addresses.index(DIV1) < max(i for i, addr in enumerate(addresses) if addr == CFGR)
        if stop_at:
            expected_gpio = [(gpio_clock, 0x10), (gpio+4, 0xFFF7), (gpio+8, 0xC0),
                             (gpio+12, 0xFFFFFF3F), (gpio, 0xFFFFFF7F), (gpio+20, 8)]
            assert [event for event in writes if event[0] == gpio_clock or gpio <= event[0] < gpio+24] == expected_gpio
    elif failure in ('bypass', 'pll3', 'unowned-pll2'):
        assert writes == supply_writes
    elif failure=='supply':
        assert writes == supply_writes
    elif failure in ('voltage', 'hse', 'pll1', 'pll2'):
        assert not any(addr == CFGR and value & 7 == 3 for addr, value in writes)
    return {'reached': stops[0], 'writes': writes, 'barriers': barriers}


def main():
    report = {}
    for project in ('RoketPas', 'RFGrountH743'):
        archive = apc.ROOT / 'legacy-snapshots/autonomy-20261206' / project
        before = verify_snapshot(archive)
        inputs = WORK / 'inputs' / project
        inputs.mkdir(parents=True, exist_ok=True)
        main = inputs / (NAME + '.mpas')
        main.write_bytes(SOURCE.replace('\n', '\r\n').encode('ascii'))
        copied = inputs / 'uSystemInit.mpas'
        copyfile(archive / copied.name, copied)
        assert sha(copied) == sha(archive / copied.name)
        for profile in ('debug', 'release'):
            out = WORK / project / profile
            build = apc.build(main, [copied], out, profile, target=TARGET, fixes=(FIX,), libraries=(LIBRARY,))
            tests = {str(mode): observe(out, mode, None) for mode in range(3)}
            tests.update({failure: observe(out, 2, failure, initial) for failure, initial in (
                ('voltage', 0), ('hse', 0), ('pll1', 0), ('pll2', 0), ('switch', 0),
                ('bypass', 1 << 18), ('pll3', 1 << 28))})
            tests['supply-timeout'] = observe(out, 2, 'supply')
            tests['latched-supply'] = observe(out, 2, None, power_latched=True)
            tests['unowned-pll2'] = observe(out, 1, 'unowned-pll2', PLL2)
            tests['reconfigure-active-plls'] = observe(out, 2, None, HSE | PLL1 | PLL2)
            report[project + '/' + profile] = {'sha256': build['sha256'], 'tests': tests}
            print(project, profile, len(tests), 'H743 clock startup paths pass', flush=True)
        assert before == verify_snapshot(archive)
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
