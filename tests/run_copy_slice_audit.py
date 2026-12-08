"""Observe an in-bounds four-argument Copy and exact native byte ranges."""
import json
from pathlib import Path
from unittest.mock import patch

import compare_targets as native
import run_record_strings as native_execution
from compat.corpus import sha
from compat.targets import TARGETS
from emulator_version import engine_info
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_SP

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'build/legacy-copy-aero'
SOURCE = ROOT / 'tests/fixtures/CopySliceNativeProbe.mpas'
MARKER = 0x600D0082
INPUT = b'ABC\0EFGHIJKLMNOP\0'
CASES = [(0,3,11), (2,5,11), (15,2,11), (0,10,11), (0,0,11), (17,0,11), (8,8,9), (0,4,11)]


def expected_result():
    expected, expected_traces = [], []
    for index,(start,count,receiver_size) in enumerate(CASES):
        source = b'\0'+INPUT[1:] if index == len(CASES)-1 else INPUT
        receiver = bytearray(b'Z'*receiver_size)
        receiver[:count] = source[start:start+count]
        terminal = count if count else 1
        receiver[terminal] = 0
        expected.extend(receiver)
        expected_traces.append({'reads': [(i,1,source[i]) for i in range(start,start+count)],
                                'writes': [(i,1,receiver[i]) for i in range(count)]+[(terminal,1,0)]})
    return expected,expected_traces


def run_case(target):
    compiler = native.prepare_native(target)
    out, built = native.build_native(compiler, target, SOURCE, [])
    symbols = {row['name']:row for row in built['symbols']}
    copy = symbols['_Copy']
    source = symbols['_SourceText']['address']
    target_address = {11:symbols['_ReceiverText']['address'],9:symbols['_TailText']['address']}
    assert symbols['_SourceText']['bytes'] == len(INPUT)
    assert symbols['_ReceiverText']['bytes'] == 11 and symbols['_TailText']['bytes'] == 9
    current_start,current_end = copy['address'],copy['address']+copy['bytes']
    calls = []
    original = native_execution.Uc

    def factory(*args):
        cpu = original(*args)
        run = cpu.emu_start

        def entry(uc, pc, width, user):
            calls.append({'reads': [], 'writes': []})

        def memory(uc, access, addr, width, value, user):
            pc = uc.reg_read(UC_ARM_REG_PC)
            if not current_start <= pc < current_end:
                return
            sp = uc.reg_read(UC_ARM_REG_SP)
            if width != 1 and sp <= addr and addr+width <= sp+32:
                return  # Unoptimized mPARM spills arguments and the loop index.
            assert width == 1 and calls, (pc,addr,width)
            _,_,dest_size = CASES[len(calls)-1]
            if access == UC_MEM_READ:
                assert source <= addr < source+len(INPUT)
                calls[-1]['reads'].append((addr-source,width,uc.mem_read(addr,width)[0]))
            else:
                dest = target_address[dest_size]
                assert dest <= addr < dest+dest_size
                calls[-1]['writes'].append((addr-dest,width,value))

        def start(*args, **kwargs):
            cpu.hook_add(UC_HOOK_CODE, entry, begin=current_start, end=current_start)
            cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, memory)
            return run(*args, **kwargs)

        cpu.emu_start = start
        return cpu

    expected, traces = expected_result()
    with patch.object(native_execution, 'Uc', factory):
        values, stats = native_execution.native_values(out, built, target, compiler, SOURCE.stem,
                                                       len(expected), MARKER, include_stats=True)
    assert values == expected and calls == traces, (target.name, values, calls)
    print(target.name, len(calls), 'cases; exact reads, writes and receiver bytes passed', flush=True)
    return {'values': values, 'inputHashes': built['inputHashes'], 'binSha256': built['sha256'],
            'listingSha256': sha(out/(SOURCE.stem+'.lst')), 'instructions': stats['executedInstructions'],
            'calls': [{'start': start,'count': count,'destinationBytes': size, **trace}
                      for (start,count,size),trace in zip(CASES,calls)]}


def main():
    native.WORK = WORK/'native'
    report = {'sourceSha256': sha(SOURCE), 'emulator': engine_info(), 'targets': {}}
    for name in ('STM32F767ZI','STM32F401RC'):
        report['targets'][name] = run_case(TARGETS[name])
    report['status'] = 'passed'
    (WORK/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
