"""Reproduce the GozStend HX711 scalar sign-mask trial and its ARM regression."""

import argparse
import json
from pathlib import Path
import random
import struct

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP

import apc
import audit_goz_f401_hx711_edges as edges
import compare_goz_f401_fpc_flags as full
from compat.goz_hx711_sign import FIX, SIGN_BITS
from run_systick_legacy import sha


ROOT = apc.ROOT
BASE = ROOT / 'build/optimize-size-cli'
WORK = ROOT / 'build/goz-f401-hx711-sign'
SIGNATURE = b'Firmware built with ARM Pascal by Codex'
RAM_BIT = 'APCRAMBITS_$$_APCREADRAMBIT$LONGWORD$LONGWORD$LONGWORD$$LONGWORD'


def build():
    record = json.loads((BASE/'f401-size/build-result.json').read_bytes())
    project = Path(record['legacyProject']['path'])
    assert sha(project) == record['legacyProject']['sha256']
    oracle = json.loads((ROOT/'reports/goz-f401-native-debug.json').read_bytes())
    for source in map(Path, record['legacyProject']['sources']):
        assert sha(source) == oracle['sourceHashes'][source.name]
    fixes = tuple(dict.fromkeys(row['id'] for row in record['sourceFixes']))
    libraries = tuple(row['id'] for row in record['runtimeLibraries'])
    for variant, profile in [('control','release'), ('candidate','debug'), ('candidate','release')]:
        result = apc.build(project, [], WORK/variant/profile, profile, libraries=libraries,
                           fixes=fixes + ((FIX,) if variant == 'candidate' else ()),
                           optimize_size=profile == 'release')
        if variant == 'control':
            assert result['sha256'] == record['sha256']


def samples():
    values = (0,1,100000,0x7FFFFF,0x800000,0xFFFFFF,0x1000000,0x1FFFFFF,
              0x2000000,0x40800000,0x40000000,0xFE000000,0x80000000,0xFFFFFFFF)
    rng = random.Random(401)
    return [(value,)*len(SIGN_BITS) for value in values] + [
        tuple(rng.getrandbits(32) for _ in SIGN_BITS) for _ in range(64)
    ]


def completed_readouts(binary, patterns):
    symbols = edges.tim3.full.symbols_at(binary.with_suffix('.symbols.txt'))
    cpu, stop, entries, address = edges.hx711.real32.build_arm_model(binary.read_bytes(), symbols)
    ram = edges.TARGET.ram_base
    initial = bytes(cpu.mem_read(ram, edges.TARGET.ram_bytes))
    stack = cpu.reg_read(UC_ARM_REG_SP)
    instruction_count = 0
    alias_base = 0x22000000
    alias_size = edges.TARGET.ram_bytes * 32
    cpu.mem_map(alias_base, alias_size)

    def read_bit_alias(uc, access, addr, size, value, user):
        assert size == 4 and addr % 4 == 0
        offset, bit = divmod((addr - alias_base) // 4, 8)
        flag = (uc.mem_read(ram + offset, 1)[0] >> bit) & 1
        uc.mem_write(addr, struct.pack('<I', flag))

    cpu.hook_add(UC_HOOK_MEM_READ, read_bit_alias, begin=alias_base, end=alias_base + alias_size - 1)

    def trace(*_):
        nonlocal instruction_count
        instruction_count += 1

    def put(unit, name, fmt, value):
        cpu.mem_write(address(unit, name), struct.pack('<'+fmt, value))

    def get(unit, name, fmt):
        return struct.unpack('<'+fmt, cpu.mem_read(address(unit, name), struct.calcsize('<'+fmt)))[0]

    cpu.hook_add(UC_HOOK_CODE, trace)
    results, instructions = [], []
    for pattern in patterns:
        cpu.mem_write(ram, initial)
        put('h','state13','B',50)
        put('h','stateUI','B',52)
        put('t','Demo','H',2)
        for channel, word in zip(SIGN_BITS, pattern, strict=True):
            put('h','HX711ResTmp'+channel,'I',word)
            put('h','Tenzo'+channel,'f',0.5)
        cpu.reg_write(UC_ARM_REG_LR, stop | 1)
        instruction_count = 0
        cpu.emu_start(entries['h'] | 1, stop, count=20_000)
        assert cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == stack
        assert get('h','state13','B') == get('h','stateUI','B') == 100
        values = []
        for (channel, bit), word in zip(SIGN_BITS.items(), pattern, strict=True):
            expected = word | ((-(1 << (bit + 1))) & 0xFFFFFFFF) if word & (1 << bit) else word
            result = get('h','HX711Res'+channel,'I')
            assert result == expected and get('h','HX711ResTmp'+channel,'I') == word
            scaled = get('h','Tenzo'+channel,'I')
            assert result != 100000 or scaled == 0x3F000000
            values.append((result, scaled))
        results.append(values)
        instructions.append(instruction_count)
    return results, instructions


def statistics(image):
    stats = json.loads((image.parent/'build-statistics.json').read_bytes())
    routine = next(row for row in stats['functions'] if row['name'] == edges.REALTIME)
    reader = next(row['address'] for row in stats['functions'] if row['name'] == RAM_BIT)
    return {'flash':stats['memory']['flashUsed'], 'ram':stats['memory']['ramStatic'],
            'routineBytes':routine['bytes'], 'routineInstructionBytes':routine['instructionBytes'],
            'ramBitCalls':sum(call['target']==reader for call in routine['calls']), 'sha256':sha(image)}


def verify():
    oracle = json.loads((ROOT/'reports/goz-f401-native-debug.json').read_bytes())['runs'][0]
    native = {case:edges.run_burst(edges.native_model(oracle)[0], args)
              for case,args in edges.SCENARIOS.items()}
    vectors = samples()
    results = {}
    for profile, baseline in [('debug',BASE/'f401-debug'), ('release',WORK/'control/release')]:
        old = baseline/'MyProject.bin'
        new = WORK/'candidate'/profile/'MyProject.bin'
        assert SIGNATURE in old.read_bytes() and SIGNATURE in new.read_bytes()
        before, _ = full.checks(old)
        after, _ = full.checks(new)
        assert before == after, [key for key in before if before[key] != after[key]]
        old_values, old_instructions = completed_readouts(old, vectors)
        new_values, new_instructions = completed_readouts(new, vectors)
        assert old_values == new_values
        reductions = [before - after for before, after in zip(old_instructions, new_instructions, strict=True)]
        assert min(reductions) > 0
        old_stats, new_stats = statistics(old), statistics(new)
        assert old_stats['ramBitCalls'] == 9 and new_stats['ramBitCalls'] == 4
        assert new_stats['flash'] < old_stats['flash'] and new_stats['ram'] == old_stats['ram']
        bursts = {}
        for case,args in edges.SCENARIOS.items():
            previous = edges.run_burst(edges.arm_model(old),args)
            current = edges.run_burst(edges.arm_model(new),args)
            assert edges.behavioral(previous) == edges.behavioral(current) == edges.behavioral(native[case])
            bursts[case] = [trace['intervals'] for trace in (previous, current)]
        results[profile] = {
            'baseline':old_stats,'candidate':new_stats, 'unchangedChecks':sorted(before),
            'completedReadouts':len(vectors), 'valuesPerReadout':len(SIGN_BITS),
            'savedInstructionsAtCompletion':[min(reductions),max(reductions)],'burstIntervals':bursts,
        }
        timing = results[profile]['savedInstructionsAtCompletion']
        print(profile, old_stats['flash'], '->', new_stats['flash'], 'bytes; completion savings', timing, flush=True)
    evidence = {'status':'passed','hardwareAccessed':False,'profiles':results}
    (WORK/'verification.json').write_text(json.dumps(evidence,indent=2)+'\n',encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compile',action='store_true',help='Rebuild the three full image controls and candidates')
    args = parser.parse_args()
    if args.compile:
        build()
    verify()


if __name__ == '__main__':
    main()
