"""Replay the same ADXL345 frames in the native and migrated GozStend images."""

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import struct

from compat.targets import TARGETS
from emulator_version import engine_info
import run_goz_f401_adxl_init as adxl
from run_systick_legacy import sha
from unicorn import UC_HOOK_MEM_READ


ROOT = adxl.ROOT
TARGET = TARGETS['STM32F401RC']
RCC_CR, RCC_PLL, RCC_CFGR = 0x40023800, 0x40023804, 0x40023808
READY_FLAGS = 0x02020002


def native_clock_model(cpu):
    cpu.mem_write(RCC_CR, struct.pack('<I', 0x83))
    cpu.mem_write(RCC_PLL, struct.pack('<I', 0x24003010))
    active_source = 0

    def clock_read(uc, access, addr, size, value, user):
        nonlocal active_source
        ctrl, pll, cfg = struct.unpack('<III', uc.mem_read(RCC_CR, 12))
        ctrl &= ~READY_FLAGS
        ctrl |= (ctrl & 0x00010001) << 1  # HSI/HSE ready after enable in this model.
        if ctrl & 0x01000000 and ctrl & (0x00020000 if pll & 0x00400000 else 2):
            ctrl |= 0x02000000
        if addr == RCC_CR:
            uc.mem_write(addr, struct.pack('<I', ctrl))
        elif addr == RCC_CFGR:
            requested = cfg & 3
            ready = (2, 0x00020000, 0x02000000, 0)[requested]
            if ctrl & ready:
                active_source = requested
            uc.mem_write(addr, struct.pack('<I', (cfg & ~12) | (active_source << 2)))

    cpu.hook_add(UC_HOOK_MEM_READ, clock_read, begin=RCC_CR, end=RCC_CFGR+3)


def replay_native(built, steps):
    image_row = built['artifacts']['bin']
    listing_row = built['artifacts']['lst']
    data = (ROOT/image_row['path']).read_bytes()
    listing_path = ROOT/listing_row['path']
    assert sha(ROOT/image_row['path']) == image_row['sha256']
    assert sha(listing_path) == listing_row['sha256']
    listing = listing_path.read_text(encoding='cp1251')
    stop_before = int(re.search(r'^;F401\.mpas, \d+ ::[^\n]*RecBufToBuffer\(RecBuf,Buffer\);\n0x([\dA-Fa-f]+)',
                                listing, re.M)[1], 16)

    def literal(symbol):
        rows = re.findall(rf'^0x([\dA-Fa-f]+)\s+0x[\dA-Fa-f]{{8}}\s+{re.escape(symbol)}\+0\s*$', listing, re.M)
        values = {struct.unpack_from('<I', data, int(offset, 16))[0] for offset in rows}
        value, = values
        assert TARGET.ram_base <= value < TARGET.ram_base + TARGET.ram_bytes, (symbol, hex(value))
        return value

    cpu, returns = adxl.prepare_image(data, TARGET, flash_base=0, stop_before=stop_before,
                                     prepare_mmio=native_clock_model)
    assert struct.unpack('<I', cpu.mem_read(RCC_CFGR, 4))[0] & 12 == 8
    address = {key: value['address'] for key, value in built['regions'].items()}
    run = adxl.replay_controller(
        cpu, returns, steps=steps, entry=stop_before, delay_entry=address['_Delay_1ms'],
        init=address['_ADXL34SottInit'], tick=address['_ADXL34Realtime'],
        step=literal('uADXL345Soft_Step'), axis_addresses=[literal(f'_Acc{axis}') for axis in 'XYZ'],
        native=True)
    return {'binSha256': image_row['sha256'], 'listingSha256': listing_row['sha256'],
            'modeledBootStoppedAt': stop_before, **run}


def main():
    native_report = json.loads((ROOT/'reports/goz-f401-native-debug.json').read_bytes())
    arm_report = json.loads((ROOT/'reports/goz-f401-adxl-init.json').read_bytes())
    assert native_report['status'] == 'passed'
    assert arm_report['scriptSha256'] == sha(Path(adxl.__file__))
    assert arm_report['originalSha256'] == sha(adxl.ORIGINAL)
    assert native_report['sourceHashes'][adxl.ORIGINAL.name] == sha(adxl.ORIGINAL)
    steps = adxl.source_audit()
    native = replay_native(native_report['runs'][0], steps)
    arms = []
    for arm in arm_report['images']:
        row = arm['files']['bin']
        image = ROOT/row['path']
        assert sha(image) == row['sha256']
        symbols = {parts[2]: int(parts[0], 16) for line in image.with_suffix('.symbols.txt').read_text().splitlines()
                   if len(parts := line.split()) == 3}
        replay = adxl.simulate(image.read_bytes(), TARGET, symbols, steps=steps)
        assert replay == arm['emulatorStartup']
        assert native['frames'] == replay['frames']
        assert native['restartStep'] == replay['restartStep']
        assert native['filterStepsPerCycle'] == replay['filterStepsPerCycle']
        for field in ('stepAfterInit', 'outputModeWithLowLatch', 'delayCalls', 'gpioBitWrites', 'gpioFields', 'sdaSamples'):
            assert native['startup'][field] == replay['startup'][field], field
        arms.append({'profile': arm['profile'], 'binSha256': row['sha256'], **replay})
    report = {'status': 'passed', 'createdUtc': datetime.now(timezone.utc).isoformat(),
              'emulator': engine_info(), 'hardwareAccessed': False,
              'scope': 'Modeled reset, isolated sensor routines and GPIO bit transactions',
              'nativeClockModel': 'HSERDY/PLLRDY follow enables and SWS follows selected ready source',
              'scriptSha256': sha(Path(__file__)), 'replayScriptSha256': sha(Path(adxl.__file__)),
              'nativeDebug': native, 'armPascal': arms}
    (ROOT/'reports/goz-f401-adxl-native-comparison.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print('Native Debug and ARM Pascal Debug/Release matched:', [frame['gpioEvents'] for frame in native['frames']])


if __name__ == '__main__':
    main()
