"""Verify numeric absolute sums, fixed DTCM writes, and the Aero15t import."""
import argparse
import json
from pathlib import Path
from unittest.mock import patch

import apc
import compare_targets as native
import run_f767_ordinary_ram_sbit as legacy_import
import run_record_strings as native_execution
from arm_emulator import execute_target
from compat.absolute_ram import WINDOW_END, WINDOW_START
from compat.corpus import sha
from compat.targets import TARGETS
from unicorn import UC_HOOK_MEM_WRITE

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'build/legacy-absolute-sum'
SOURCE = ROOT / 'tests/fixtures/AbsoluteSumProbe.mpas'
UNIT = ROOT / 'tests/fixtures/AbsoluteSumStorage.mpas'
TARGET = TARGETS['STM32F767ZI']
MARKER = 0x600D0081
EXPECTED = [0x2000F000,0x2000F002,0x33442211,0x2000F0EE,0xABCC2233,0xABCC]
NATIVE_VALUES = [0x2000F000,0x2000F002,0xA1B2C3D4,0x2000F0EE,0x00112233,0xABCD]
EXPECTED_WRITES = [(WINDOW_START,4,0xA1B2C3D4), (WINDOW_START,1,0x11), (WINDOW_START+1,1,0x22),
                   (WINDOW_START+2,2,0x3344), (WINDOW_END-4,4,0x00112233),
                   (WINDOW_END-2,2,0xABCD), (WINDOW_END-4,4,0xABCC2233)]
EXPECTED_MEMORY = (b'\xa5'*4 + bytes.fromhex('11224433') + b'\xa5'*(WINDOW_END-WINDOW_START-8)
                   + bytes.fromhex('3322ccab') + b'\xa5'*4)


def verify_native():
    native.WORK = WORK/'native'
    compiler = native.prepare_native(TARGET)
    out, built = native.build_native(compiler, TARGET, SOURCE, [UNIT])
    original = native_execution.Uc
    writes = []
    cpus = []

    def factory(*args):
        cpu = original(*args)
        cpus.append(cpu)
        run = cpu.emu_start

        def watch(uc, access, addr, width, value, user):
            writes.append((addr,width,value & ((1 << (width*8))-1)))

        def start(*args, **kwargs):
            cpu.hook_add(UC_HOOK_MEM_WRITE, watch, begin=WINDOW_START-4, end=WINDOW_END+3)
            return run(*args, **kwargs)

        cpu.emu_start = start
        return cpu

    with patch.object(native_execution, 'Uc', factory):
        values, stats = native_execution.native_values(out, built, TARGET, compiler, SOURCE.stem,
                                                       len(NATIVE_VALUES), MARKER, include_stats=True)
    startup, application = writes[:-len(EXPECTED_WRITES)], writes[-len(EXPECTED_WRITES):]
    assert values == NATIVE_VALUES and application == EXPECTED_WRITES, (values, application)
    assert startup == [(address,4,0) for address in range(WINDOW_START-4,WINDOW_END,4)], startup
    memory = bytes(cpus[0].mem_read(WINDOW_START-4,len(EXPECTED_MEMORY)))
    native_memory = (bytes(4) + EXPECTED_MEMORY[4:8] + bytes(WINDOW_END-WINDOW_START-8)
                     + EXPECTED_MEMORY[-8:])
    assert memory == native_memory
    return {'values': values, 'instructions': stats['executedInstructions'], 'writes': application,
            'startupWrites': startup, 'dtcmWithGuards': memory.hex(),
            'binSha256': built['sha256'], 'inputs': built['inputHashes'],
            'listingSha256': sha(out/(SOURCE.stem+'.lst'))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-only', action='store_true')
    args = parser.parse_args()
    report = {'sourceSha256': {path.name:sha(path) for path in (SOURCE,UNIT)}, 'native': verify_native()}
    if args.native_only:
        (WORK/'native.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
        print('mPARM exact addresses, startup and seven application writes passed', flush=True)
        return
    report['profiles'] = {}
    for profile in ('debug','release'):
        out = WORK/profile
        result = apc.build(SOURCE,[UNIT],out,profile,target=TARGET.name)
        values, stats = execute_target(out,SOURCE.stem,len(EXPECTED),MARKER,TARGET,inspect_dtcm=True)
        assert values == EXPECTED and stats['dtcmWrites'] == EXPECTED_WRITES, (profile, values, stats)
        assert bytes.fromhex(stats['dtcmWithGuards']) == EXPECTED_MEMORY
        generated = (out/'generated'/f'{UNIT.stem}.pas').read_text(encoding='utf-8')
        for placement in ('Byte absolute $2000F000','Word absolute $2000F002',
                          'LongWord absolute $2000F0EC','Word absolute $2000F0EE'):
            assert placement in generated
        report['profiles'][profile] = {'values': values, 'trace': stats, 'binSha256': result['sha256'],
                                        'disasmSha256': sha(out/(SOURCE.stem+'.disasm.txt'))}
        print(TARGET.name, profile, 'seven DTCM writes and untouched guard bytes passed', flush=True)
    with patch.object(legacy_import, 'WORK', WORK/'full-import'):
        attempt = legacy_import.project_attempt('Aero15t','Aero15t')
    diagnostic = attempt.get('diagnostic','')
    assert 'uPerf.mpas(46,26)' not in diagnostic, attempt
    report['aero15t'] = attempt
    report['status'] = 'passed'
    (WORK/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print('Aero15t',attempt,flush=True)


if __name__ == '__main__':
    main()
