"""Execute Aero15t Ethernet configuration and startup with modeled MAC and PHY registers."""

import argparse
import json
from pathlib import Path

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ

from run_f767_clock_startup import RCC_CFG, RCC_PLL
from run_f767_goz_uart import build_machine, load, read_symbols, store
from run_f767_i2c2_runtime import call


ETH = 0x40028000
MACCR, MIIAR, MIIDR = ETH, ETH + 0x10, ETH + 0x14
MACA0HR, MACA0LR = ETH + 0x40, ETH + 0x44
DMABMR, DMARDLAR, DMATDLAR, DMAOMR = (ETH + a for a in (0x1000, 0x100C, 0x1010, 0x1018))
SYSCFG_PMC, CYCCNT = 0x40013804, 0xE0001004
GPIO_PORTS = {0x40020000: (1, 2, 7), 0x40020400: (13,), 0x40020800: (1, 4, 5), 0x40021800: (11, 13)}


def observe(out):
    symbols = read_symbols(out / 'Aero15t.symbols.txt')
    cpu = build_machine((out / 'Aero15t.bin').read_bytes(), symbols)
    cpu.mem_map(CYCCNT & ~0xFFF, 0x1000)
    store(cpu, RCC_CFG, 0x940A)
    store(cpu, RCC_PLL, 0x29403604)
    cycles = 0
    phy, dma = [], []
    pending = None

    def simulated_time(machine, _access, address, width, _value, _context):
        nonlocal cycles
        assert width == 4
        cycles = (cycles + 0x01000000) & 0xFFFFFFFF
        store(machine, address, cycles)

    def simulate_register(machine, access, addr, width, value, _context):
        nonlocal pending
        assert width == 4, (hex(addr), width)
        if access == UC_MEM_READ:
            if addr == DMABMR:
                store(machine, addr, load(machine, addr) & ~1)
            if addr == MIIAR and pending is not None:
                store(machine, addr, pending & ~1)
                pending = None
        elif addr == DMABMR:
            dma.append(value)
        elif addr == MIIAR and value & 1:
            assert (value >> 11) & 31 == 0
            assert value & 0x1C == 0x10, hex(value)
            register = (value >> 6) & 31
            if value & 2:
                phy.append(('write', register, load(machine, MIIDR)))
            else:
                reply = {0: 0, 1: 0x24, 31: 0x10}[register]
                store(machine, MIIDR, reply)
                phy.append(('read', register, reply))
            pending = value

    cpu.hook_add(UC_HOOK_MEM_READ, simulated_time, begin=CYCCNT, end=CYCCNT + 3)
    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, simulate_register, begin=ETH, end=ETH + 0x1FFF)
    config = symbols['U_$DRV_ETHERNET_$$_ETH_CONFIG']
    call(cpu, symbols['DRV_ETHERNET_$$_ETHER_INIT$TETH_CONFIG'], config)
    metadata = json.loads((out / 'build-result.json').read_text(encoding='utf-8'))
    bench = next((entry for entry in metadata['sourceFixes'] if entry['id'] == 'goz-f767-windows-ip'), None)
    ip = bytes(map(int, bench['ipv4'].split('.'))) if bench else bytes((192, 168, 0, 20))
    mac = b'\xDE\xAD' + ip
    assert bytes(cpu.mem_read(config + 17, 6)) == mac
    assert bytes(cpu.mem_read(config + 31, 4)) == ip

    started = call(cpu, symbols['DRV_ETHERNET_$$_ETHER_START$TETH_CONFIG$$LONGBOOL'], config)
    assert started
    assert phy == [('write', 0, 0x8000), ('read', 0, 0), ('read', 1, 0x24),
                   ('write', 0, 0x1000), ('read', 1, 0x24), ('read', 31, 0x10)], phy
    assert dma[0] & 1
    assert load(cpu, SYSCFG_PMC) & (1 << 23)
    assert load(cpu, MACA0HR) & 0xFFFF == int.from_bytes(mac[4:], 'little')
    assert load(cpu, MACA0LR) == int.from_bytes(mac[:4], 'little')
    assert load(cpu, MACCR) & 0xC == 0xC
    assert load(cpu, DMAOMR) & ((1 << 13) | (1 << 1)) == ((1 << 13) | (1 << 1))
    for port, pins in GPIO_PORTS.items():
        for pin in pins:
            assert (load(cpu, port) >> (pin * 2)) & 3 == 2, (hex(port), pin)
            assert (load(cpu, port + 0x20 + (pin // 8) * 4) >> ((pin % 8) * 4)) & 15 == 11, (hex(port), pin)

    lists = {}
    for direction, register in (('rx', DMARDLAR), ('tx', DMATDLAR)):
        base = address = load(cpu, register)
        descriptors = []
        for _ in range(4):
            assert 0x20020000 <= address < 0x20080000 and address % 4 == 0
            assert address not in descriptors
            descriptors.append(address)
            buf = load(cpu, address + 8)
            assert 0x20020000 <= buf < 0x20080000
            assert bool(load(cpu, address) & 0x80000000) == (direction == 'rx')
            address = load(cpu, address + 12)
        assert address == base
        lists[direction] = [f'0x{value:08X}' for value in descriptors]
    return {'sha256': metadata['sha256'], 'ipv4': '.'.join(map(str, ip)), 'mac': mac.hex(':'),
            'transactions': phy, 'descriptorChains': lists, 'hardwareTested': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('images', type=Path, nargs='+')
    args = parser.parse_args()
    for out in args.images:
        result = observe(out)
        (out / 'ethernet-init.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
        print(out, result, flush=True)


if __name__ == '__main__':
    main()
