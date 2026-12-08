"""Verify GozStend telemetry packing against the previous complete image."""

from functools import reduce
import hashlib
import itertools
import json
from operator import xor
from pathlib import Path
import random
import struct
from unittest.mock import patch

import apc
from compat.fixes import GOZ_TELEMETRY_SHA256, prepare_fixed_sources
import run_goz_f401_pwm_cases as pwm
import run_goz_f401_tim3 as tim3
from run_systick_legacy import sha
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP


ROOT = apc.ROOT
WORK = ROOT / 'build/goz-f401-pack-telemetry'
FIX = 'goz-pack-telemetry'
TARGET = tim3.TARGET
ENTRY = 'DEV1585_$$_RECBUFTOBUFFER$TRECBUF$TBUFFER'
SEND = 'UUSART1DMA2P401_$$_SENDBUFUSART1DMA2$PBYTE$LONGWORD'
MEMCPY = 'MIKROCOMPAT_$$_MIKROMEMCPY$POINTER$POINTER$WORD'
SPANS = ((0, 5), (8, 49), (50, 62), (64, 69))
PLACEMENTS = ((0, 128), (0, 512), (0, 0), (0, 1), (0, 5), (0, 8),
              (0, 25), (0, 63), (4, 0), (8, 1), (24, 3), (64, 7))


def samples():
    rng = random.Random(1585)
    result = [(0.0, 0.0, 0.0, 0.0, 0.0, 0, 0, 0, 0, 0, 0),
              (-1.25, 16.5, 0.125, -0.5, 123.75, 0xffffffff, 0x7fffffff, -32768, 32767, 1, 32767)]
    for _ in range(8):
        result.append(tuple([rng.uniform(-1e3, 1e3) for _ in range(5)]
                            + [rng.getrandbits(32) for _ in range(2)]
                            + [rng.randrange(-32768, 32768) for _ in range(4)]))
    return result


def trace_packets(image):
    data = image.read_bytes()
    symbols = tim3.full.symbols_at(image.with_suffix('.symbols.txt'))
    stop = symbols['PASCALMAIN']
    cpu, _ = tim3.full.adxl.prepare_image(data, TARGET, flash_base=TARGET.flash_base, stop_before=stop)
    stack = cpu.reg_read(UC_ARM_REG_SP)
    scratch = TARGET.ram_base + 0x4000
    blank = bytes((i * 73 + 19) & 0xFF for i in range(768))
    globals_ = [(f'U_$UHX711_$$_TENZO{k}', 'f') for k in ('U', 'I', '3', '1', '2')]
    globals_ += [(f'U_$UTIMER401_$$_{k}', 'I') for k in ('FAZCNTRES', 'OPTOCNTRES')]
    globals_ += [(f'U_$UADXL345SOFT_$$_ACC{k}', 'h') for k in ('X', 'Y', 'Z', 'VIB')]
    observations = []
    for sample, (record, buffer) in itertools.product(samples(), PLACEMENTS):
        cpu.mem_write(scratch, blank)
        for (name, fmt), value in zip(globals_, sample, strict=True):
            cpu.mem_write(symbols[name], struct.pack('<' + fmt, value))
        cpu.reg_write(UC_ARM_REG_SP, stack)
        cpu.reg_write(UC_ARM_REG_LR, stop | 1)
        cpu.reg_write(UC_ARM_REG_R0, scratch + record)
        cpu.reg_write(UC_ARM_REG_R1, scratch + buffer)
        cpu.emu_start(symbols[ENTRY] | 1, symbols[SEND], count=20000)
        assert cpu.reg_read(UC_ARM_REG_PC) == symbols[SEND]
        assert [cpu.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1)] == [scratch + buffer, 64]
        memory = bytes(cpu.mem_read(scratch, len(blank)))
        packet = memory[buffer:buffer+64]
        assert packet[63] == reduce(xor, packet[3:63], 0)
        if buffer >= record + 72:
            record_data = memory[record:record+72]
            assert packet[:63] == b''.join(record_data[start:end] for start, end in SPANS)
            assert packet[:5] == bytes.fromhex('24 52 3e 3a 03')
        observations.append(memory)
    return observations


def packing_stats(folder):
    stats = json.loads((folder / 'build-statistics.json').read_bytes())
    routines = {function['name']: function for function in stats['functions']}
    serializer = routines[ENTRY]
    return {'flashBytes': stats['memory']['flashUsed'],
            'serializerThumbBytes': serializer['instructionBytes'],
            'memcpySites': sum(site.get('target') == routines[MEMCPY]['address'] for site in serializer['calls'])}


def main():
    native = json.loads((ROOT / 'reports/goz-f401-native-debug.json').read_bytes())
    inputs = ROOT / native['runPath'] / 'inputs'
    for name, digest in native['sourceHashes'].items():
        assert sha(inputs / name) == digest
    source = inputs / 'Dev1585.mpas'
    original = source.read_bytes().decode('cp1251')
    (prepared,), late, applied = prepare_fixed_sources([source], [original], [FIX])
    assert not late and applied[0]['sha256'] == GOZ_TELEMETRY_SHA256
    assert list(map(len, original.splitlines(keepends=True))) == list(map(len, prepared.splitlines(keepends=True)))

    previous = {}
    project = inputs / 'F401.mppar'
    for profile in ('release', 'debug'):
        folder = WORK / 'baseline' / profile
        built = apc.build(project, [], folder, profile, libraries=tim3.full.LIBRARIES,
                          fixes=[*tim3.full.FIXES, 'goz-real32', pwm.FIX])
        image = Path(built['elf']).with_suffix('.bin')
        assert sha(image) == built['sha256']
        previous[profile] = image, built['staticRamBytes']
    with patch.object(tim3, 'WORK', WORK / 'optimized'):
        profiles = tim3.compare_images(tim3.BASELINE, project, extra_fixes=[pwm.FIX, FIX])
    for result in profiles:
        profile = result['profile']
        before, previous_ram = previous[profile]
        after = WORK / 'optimized' / profile / 'MyProject.bin'
        assert sha(after) == result['imageSha256']
        source_bytes, target_bytes = trace_packets(before), trace_packets(after)
        for sample_index, (expected, observed) in enumerate(zip(source_bytes, target_bytes, strict=True)):
            assert observed == expected, (profile, sample_index)
        assert result['staticRamBytes'] == previous_ram
        old, new = packing_stats(before.parent), packing_stats(after.parent)
        assert old['memcpySites'] >= 30 and new['memcpySites'] == 4, (old, new)
        assert old['serializerThumbBytes'] > new['serializerThumbBytes']
        assert old['flashBytes'] > new['flashBytes']
        result.pop('beforeFlashBytes')
        result.update(previous={'sha256': sha(before), **old}, statistics=new, verifiedPackets=len(target_bytes),
                      packetCasesSha256=hashlib.sha256(b''.join(target_bytes)).hexdigest())
    report = {'status': 'passed', 'hardwareAccessed': False,
              'fix': FIX, 'sourceSha256': GOZ_TELEMETRY_SHA256, 'profiles': profiles}
    (ROOT / 'reports/goz-f401-pack-telemetry.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print('Packed the same telemetry and CRC for 120 packet cases in both profiles.', flush=True)


if __name__ == '__main__':
    main()
