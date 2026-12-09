"""Verify three F767 CEN reads and the exact 32-bit RAM bit writes."""

import argparse
from contextlib import contextmanager
import json
from unittest.mock import patch

import apc
import arm_emulator as arm
import compare_targets as native
import run_record_strings as native_execution
from compat.corpus import sha, verify_snapshot
from compat.frontend import CompatibilityError
from compat.targets import get_target
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ


WORK = native.ROOT / 'build/f767-timer-counter-reads'
TARGET = get_target('STM32F767ZI')
STATUS = 0x2000F000
TIMERS = [(5, 0x40000C00, 3), (2, 0x40000000, 4), (3, 0x40000400, 5)]
CASES = [(0xA55A00D5, (0xF0000001, 0x80000000, 0x7FFFFFFF)),
         (0x5AA5002A, (0xFFFF0000, 0xFFFFFFFD, 0xAAAAAAA0))]
MARKER = 0x600D00A4


def expected_trace():
    trace, results = [], []
    for seed, words in CASES:
        state = seed
        trace.append(('write', STATUS, 4, state))
        for (_, address, bit), word in zip(TIMERS, words):
            trace.extend([('read', address, 4, word), ('read', STATUS, 4, state)])
            state = (state & ~(1 << bit)) | ((word & 1) << bit)
            trace.append(('write', STATUS, 4, state))
        trace.append(('read', STATUS, 4, state))
        results.append(state)
    return trace, results


TRACE, RESULTS = expected_trace()


def fixture():
    reads = '\n'.join(f'  FlagFromTIM{timer}:=CEN_TIM{timer}_CR1_bit;' for timer, _, _ in TIMERS)
    body = '\n'.join(f'  ProbeStatus:=${seed:08X};\n{reads}\n  RecordStatus(ProbeStatus,{index});'
                     for index, (seed, _) in enumerate(CASES))
    source = f'''program TimerCounterTrace;
var ProbeStatus:DWord; absolute 0x{STATUS:08X};
    FlagFromTIM5:sbit at ProbeStatus.B3;
    FlagFromTIM2:sbit at ProbeStatus.B4;
    FlagFromTIM3:sbit at ProbeStatus.B5;
    Results:array[0..{len(CASES)}] of DWord;
procedure RecordStatus(var Value:DWord; Index:Byte);
begin
  Results[Index]:=Value;
end;
begin
{body}
  Results[{len(CASES)}]:=${MARKER:08X};
  while true do;
end.
'''
    folder = WORK / 'inputs'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / 'TimerCounterTrace.mpas'
    data = source.replace('\n', '\r\n').encode('ascii')
    if path.exists():
        assert path.read_bytes() == data, path
    else:
        path.write_bytes(data)
    return path


@contextmanager
def watch(emulator, *, map_timers):
    registers = {address for _, address, _ in TIMERS}
    seeds = dict(CASES)
    original = emulator.Uc
    trace = []

    def factory(*args):
        cpu = original(*args)
        execute = cpu.emu_start
        active = False

        def hook(uc, operation, address, width, value, _user):
            nonlocal active
            write = operation != UC_MEM_READ
            if write and address == STATUS and width == 4 and value in seeds:
                for (_, register, _), word in zip(TIMERS, seeds[value]):
                    uc.mem_write(register, word.to_bytes(4, 'little'))
                active = True
            if active and (address == STATUS or address in registers):
                if not write:
                    value = int.from_bytes(uc.mem_read(address, width), 'little')
                trace.append(('write' if write else 'read', address, width, value))

        def start(*args, **kwargs):
            if map_timers:
                cpu.mem_map(0x40000000, 0x1000)
            cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, hook)
            return execute(*args, **kwargs)

        cpu.emu_start = start
        return cpu

    with patch.object(emulator, 'Uc', factory):
        yield trace
    assert trace == TRACE, trace


def run_native(entry):
    with patch.object(native, 'WORK', WORK / 'native'):
        compiler = native.prepare_native(TARGET)
        out, result = native.build_native(compiler, TARGET, entry, [])
        with watch(native_execution, map_timers=False) as trace:
            values = native_execution.native_values(out, result, TARGET, compiler, entry.stem, len(CASES), MARKER)
    assert values == RESULTS, values
    return {'values': values, 'trace': trace, 'binSha256': result['sha256'],
            'deviceDefinesSha256': sha(compiler / 'Defs/STM32F767ZI.mpas'),
            'listingSha256': sha(out / (entry.stem + '.lst'))}


def import_project():
    project = native.ROOT / 'legacy-snapshots/autonomy-20261206/GOZ-Shuttle'
    includes = native.ROOT / 'legacy-snapshots/include-dependencies/2a0aa9370b00a96b'
    snapshots = [verify_snapshot(path) for path in (project, includes)]
    try:
        built = apc.build(project / 'G3D.mppar', [], WORK / 'goz-shuttle', 'release',
                          include_dirs=[includes], fixes=['ether-address-copies'])
    except CompatibilityError as error:
        result = {'status': 'stopped', 'diagnostic': str(error).replace(str(project), '$SNAPSHOT')}
        assert 'uPerf.mpas(623,18)' not in result['diagnostic'] or error.code != 'MP022', result
    else:
        result = {'status': built['status']}
    assert [verify_snapshot(path) for path in (project, includes)] == snapshots
    result['inputCounts'] = [len(item['files']) for item in snapshots]
    result['projectSha256'] = sha(project / 'G3D.mppar')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-only', action='store_true')
    args = parser.parse_args()
    entry = fixture()
    report = {'sourceSha256': sha(entry), 'target': TARGET.name, 'mPARM': run_native(entry),
              'profiles': {}, 'hardwareTested': False}
    if not args.native_only:
        for profile in ('debug', 'release'):
            out = WORK / profile
            result = apc.build(entry, [], out, profile, target=TARGET.name)
            with watch(arm, map_timers=True) as trace:
                values, _ = arm.execute_target(out, entry.stem, len(CASES), MARKER, TARGET, inspect_dtcm=True)
            assert values == RESULTS, (profile, values)
            report['profiles'][profile] = {'values': values, 'trace': trace, 'binSha256': result['sha256'],
                                          'disassemblySha256': sha(out / (entry.stem + '.disasm.txt'))}
        report['GOZ-Shuttle'] = import_project()
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
