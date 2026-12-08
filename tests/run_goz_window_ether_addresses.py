"""Compare the lowered GOZ-Window MAC/IP copy routines with the reference image."""

import itertools
import json
import struct

import apc
from compat.fixes import GOZ_WINDOW_ETH_SHA256, prepare_fixed_sources
from compat.targets import get_target
from run_dma_config import write
from run_systick_legacy import sha
from unicorn import UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_SP, UC_ARM_REG_XPSR,
                               UC_CPU_ARM_CORTEX_M7)


ROOT = apc.ROOT
WORK = ROOT / 'build/goz-window-f767/ether-address-test'
TARGET = get_target('STM32F767ZI')
FIX = 'goz-window-ether-addresses'
ROUTINES = {'GetMAC': (4, 2), 'SetMAC': (4, 2), 'GetIP': (4,), 'SetIP': (4,)}
BYTES = bytes(range(32))
READY = 0x600D0396


def isolate_driver():
    snapshot = ROOT / 'legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet/Drv_Ethernet.mpas'
    original = snapshot.read_bytes().decode('cp1251')
    (prepared,), remaining, applied = prepare_fixed_sources([snapshot], [original], [FIX])
    assert not remaining and applied[0]['sha256'] == GOZ_WINDOW_ETH_SHA256
    assert len(prepared) == len(original)
    assert [len(row) for row in prepared.splitlines(keepends=True)] == [
        len(row) for row in original.splitlines(keepends=True)]
    copy = WORK / 'changed' / snapshot.name
    copy.parent.mkdir(parents=True, exist_ok=True)
    copy.write_bytes(snapshot.read_bytes() + b' ')
    try:
        prepare_fixed_sources([copy], [copy.read_bytes().decode('cp1251')], [FIX])
    except ValueError as exc:
        assert 'FIX001:' in str(exc)
    else:
        raise AssertionError('Ethernet source fix accepted changed bytes')

    start, stop = (prepared.index('Procedure ' + name) for name in ('GetMAC', 'Swap_Word'))
    routines = prepared[start:stop]
    headers = [line for line in routines.splitlines() if line.startswith('Procedure ')]
    assert len(headers) == len(ROUTINES) and 'asm' not in routines.lower()
    return write(WORK / 'inputs/Drv_Ethernet.mpas', '''unit Drv_Ethernet;
type TMAC_Addr = array[0..5] of Byte;
     TIP_Addr = array[0..3] of Byte;
''' + '\n'.join(headers) + '\nimplementation\n' + routines + 'end.\n')


def machine(code):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(TARGET.flash_base, TARGET.flash_bytes)
    cpu.mem_map(TARGET.ram_base, TARGET.ram_bytes)
    cpu.mem_write(TARGET.flash_base, code)
    return cpu


def invoke(cpu, address, name, source, destination):
    location = TARGET.ram_base + 0x10000
    cpu.mem_write(location, BYTES)
    pointers = [location + source, location + destination]
    if name.startswith('Set'):
        pointers.reverse()
    for register, value in zip((UC_ARM_REG_R0, UC_ARM_REG_R1), pointers):
        cpu.reg_write(register, value)
    cpu.reg_write(UC_ARM_REG_SP, TARGET.stack_top)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    cpu.reg_write(UC_ARM_REG_LR, TARGET.flash_base | 1)
    cpu.emu_start(address | 1, TARGET.flash_base, count=2000)
    assert cpu.reg_read(UC_ARM_REG_PC) == TARGET.flash_base
    assert cpu.reg_read(UC_ARM_REG_SP) == TARGET.stack_top
    return bytes(cpu.mem_read(location, len(BYTES)))


def oracle(widths, source, destination):
    expected = bytearray(BYTES)
    for count in widths:
        expected[destination:destination+count] = expected[source:source+count]
        source += count
        destination += count
    return expected


def probe_source(folder):
    return write(folder / 'AddressCopyProbe.mpas', '''program AddressCopyProbe;
uses Drv_Ethernet;
var Buffer: array[0..15] of Byte; Mac: TMAC_Addr; IP: TIP_Addr;
    Ready: DWord;
begin
  GetMAC(@Buffer[1],Mac); SetMAC(@Buffer[3],Mac);
  GetIP(@Buffer[2],IP); SetIP(@Buffer[4],IP);
  Ready := $600D0396;
  while Read32(DWord(@Ready))=$600D0396 do;
end.
''')


def compile_probe(source, unit, folder, profile):
    result = apc.build(source, [unit], folder, profile, target=TARGET.name)
    image = folder / 'AddressCopyProbe.bin'
    assert sha(image) == result['sha256']
    current = machine(image.read_bytes())
    symbols = {parts[2]: int(parts[0], 16)
               for line in image.with_suffix('.symbols.txt').read_text().splitlines()
               if len(parts := line.split()) == 3}
    ready, = (value for label, value in symbols.items() if label.endswith('_$$_READY'))
    current.mem_map(0xE000E000, 0x2000)
    stack, reset = struct.unpack_from('<II', image.read_bytes())
    current.reg_write(UC_ARM_REG_SP, stack)
    current.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    current.emu_start(reset, 0, count=5000)
    assert current.mem_read(ready, 4) == struct.pack('<I', READY)
    metadata = {'profile': profile, 'imageSha256': result['sha256'],
                'disasmSha256': sha(image.with_suffix('.disasm.txt'))}
    return current, symbols, metadata


def main():
    unit = isolate_driver()
    source = probe_source(WORK / 'inputs')
    audit = json.loads((ROOT / 'reports/goz-window-ether-address-audit.json').read_bytes())
    reference = json.loads((ROOT / 'reports/goz-window-f767-reference.json').read_bytes())
    native = ROOT / reference['logs'] / 'GOZWindow.bin'
    assert sha(native) == audit['nativeBinSha256']
    old = machine(native.read_bytes())
    native_entries = {name:int(rows[0]['address'],16) for name,rows in audit['routines'].items()}
    report = {'status': 'passed', 'hardwareTested': False, 'fix': FIX, 'sourceSha256': GOZ_WINDOW_ETH_SHA256,
              'nativeImageSha256': sha(native), 'nativeListingSha256': audit['listingSha256'], 'profiles': []}
    for profile in ('release', 'debug'):
        folder = WORK / profile
        current, symbols, metadata = compile_probe(source, unit, folder, profile)
        comparisons = 0
        for name, widths in ROUTINES.items():
            entry, = (value for label, value in symbols.items()
                      if label.startswith(f'DRV_ETHERNET_$$_{name.upper()}$'))
            for start, end in itertools.product(range(12), repeat=2):
                previous = invoke(old, native_entries[name], name, start, end)
                actual = invoke(current, entry, name, start, end)
                assert previous == actual == oracle(widths, start, end), (profile, name, start, end)
                comparisons += 1
        report['profiles'].append(dict(metadata, comparisons=comparisons))
    (ROOT / 'reports/goz-window-ether-address-fix.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print('Four routines match mPARM for 1152 overlapping and distinct buffer comparisons.', flush=True)


if __name__ == '__main__':
    main()
