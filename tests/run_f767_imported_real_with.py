"""Check Real32 stores from WITH on an ordinary exported record."""

import argparse
from contextlib import contextmanager
import json
from struct import pack, unpack
from unittest.mock import patch

import apc
import arm_emulator as arm
import compare_targets as native
import run_record_strings as native_execution
from compat.corpus import sha, verify_snapshot
from compat.frontend import CompatibilityError
from compat.targets import get_target
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ


WORK = native.ROOT / 'build/f767-imported-real-with'
TARGET = get_target('STM32F767ZI')
MARKER = 0x600D00A5
INPUTS = ('InputX', 'InputY', 'OffsetX', 'OffsetY', 'InputCos', 'InputSin')
FIELDS = ('PosX', 'PosY', 'PosCos', 'PosSin')
CASES = [(0x3FC00000, 0xC0000000, 0x3E800000, 0x41800000, 0x80000000, 0xBF000000),
         (0x4B800000, 0xBF800000, 0x3F800000, 0xC3000000, 0x00800000, 0x00000000)]


def real32_sum(a, b):
    ax, bx = [unpack('<f', pack('<I', word))[0] for word in (a, b)]
    return unpack('<I', pack('<f', ax + bx))[0]


def expected_trace():
    trace, results = [], []
    for x, y, dx, _dy, cosine, sine in CASES:
        sum_x, sum_y = real32_sum(x, dx), real32_sum(y, dx)
        results.extend([sum_x, sum_y, cosine, sine])
        trace.extend([('read', 'OffsetX', 4, dx), ('read', 'InputX', 4, x), ('write', 'PosX', 4, sum_x),
                      ('read', 'OffsetX', 4, dx), ('read', 'InputY', 4, y), ('write', 'PosY', 4, sum_y),
                      ('read', 'InputCos', 4, cosine), ('write', 'PosCos', 4, cosine),
                      ('read', 'InputSin', 4, sine), ('write', 'PosSin', 4, sine)])
    return trace, results


TRACE, RESULTS = expected_trace()


def fixtures():
    folder = WORK / 'inputs'
    folder.mkdir(parents=True, exist_ok=True)
    body = []
    for index, values in enumerate(CASES):
        body.extend(f'  PutBits({name},${word:08X});' for name, word in zip(INPUTS, values))
        body.append('  ApplyView;')
        body.extend(f'  Results[{index * len(FIELDS) + slot}]:=GetBits(PositionView.{name});'
                    for slot, name in enumerate(FIELDS))
    entry = '\n'.join(body)
    sources = {
        'PositionStore.mpas': '''unit PositionStore;
type PositionRecord = record
  Padding:DWord;
  PosX,PosY,PosCos,PosSin:Real;
end;
var PositionView:PositionRecord;
implementation
end.
''',
        'SampleInputs.mpas': '''unit SampleInputs;
var InputX,InputY,OffsetX,OffsetY,InputCos,InputSin:Real;
implementation
end.
''',
        'ImportedRealView.mpas': f'''program ImportedRealView;
uses PositionStore, SampleInputs;
type TagRecord = record Text:string[4]; end;
var Tag:TagRecord;
    Results:array[0..{len(RESULTS)}] of DWord;
procedure PutBits(var Destination:Real; Value:DWord);
var Raw:^DWord;
begin
  Raw:=@Destination;
  Raw^:=Value;
end;
function GetBits(var Source:Real):DWord;
var Raw:^DWord;
begin
  Raw:=@Source;
  Result:=Raw^;
end;
procedure ApplyView;
begin
  with PositionView do begin
    PosX:=InputX+OffsetX;
    PosY:=InputY+OffsetX;
    PosCos:=InputCos;
    PosSin:=InputSin;
  end;
end;
begin
  Tag.Text:='AB';
{entry}
  Results[{len(RESULTS)}]:=${MARKER:08X};
  while true do;
end.
''',
    }
    for name, text in sources.items():
        path = folder / name
        data = text.replace('\n', '\r\n').encode('ascii')
        if path.exists():
            assert path.read_bytes() == data, path
        else:
            path.write_bytes(data)
    return folder / 'ImportedRealView.mpas', [folder / 'PositionStore.mpas', folder / 'SampleInputs.mpas']


@contextmanager
def watch(emulator, addresses, *, native_order=False):
    original = emulator.Uc
    watched = {address: name for name, address in addresses.items()}
    trace = []

    def factory(*args):
        cpu = original(*args)
        execute = cpu.emu_start
        active = False
        seeded = False

        def hook(uc, operation, address, width, value, _user):
            nonlocal active, seeded
            write = operation != UC_MEM_READ
            name = watched.get(address)
            if write and name == 'InputX' and value in {case[0] for case in CASES}:
                seeded = True
            if seeded and write and name == 'InputSin':
                active = True
                seeded = False
                return
            if active and name:
                if not write:
                    value = int.from_bytes(uc.mem_read(address, width), 'little')
                trace.append(('write' if write else 'read', name, width, value))
                if write and name == 'PosSin':
                    active = False

        def start(*args, **kwargs):
            cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, hook)
            return execute(*args, **kwargs)

        cpu.emu_start = start
        return cpu

    with patch.object(emulator, 'Uc', factory):
        yield trace
    if native_order:
        assert trace == TRACE, trace
    else:
        assert len(trace) == len(TRACE), trace
        actual = list(trace)
        expected = list(TRACE)
        for start in range(0, len(TRACE), 10):
            for offset in (start, start + 3):
                actual[offset:offset + 2] = sorted(actual[offset:offset + 2])
                expected[offset:offset + 2] = sorted(expected[offset:offset + 2])
        assert actual == expected, trace


def locations(resolve):
    base = resolve('PositionView')
    return {**{name: resolve(name) for name in INPUTS},
            **{name: base + 4 * (slot + 1) for slot, name in enumerate(FIELDS)}}


def run_native(entry, units):
    with patch.object(native, 'WORK', WORK / 'native'):
        compiler = native.prepare_native(TARGET)
        out, result = native.build_native(compiler, TARGET, entry, units, libraries=['__Lib_String.emcl'])
        symbols = {row['name']: row['address'] for row in result['symbols']}
        with watch(native_execution, locations(lambda name: symbols['_' + name]), native_order=True) as trace:
            values = native_execution.native_values(out, result, TARGET, compiler, entry.stem, len(RESULTS), MARKER)
    assert values == RESULTS, values
    return {'values': values, 'trace': trace, 'binSha256': result['sha256'],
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
        assert 'uTranslate.mpas(274,14)' not in result['diagnostic'] or error.code != 'MP016', result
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
    entry, units = fixtures()
    report = {'sourceSha256': {path.name: sha(path) for path in [entry, *units]},
              'target': TARGET.name, 'mPARM': run_native(entry, units), 'profiles': {}, 'hardwareTested': False}
    if not args.native_only:
        for profile in ('debug', 'release'):
            out = WORK / profile
            result = apc.build(entry, units, out, profile, target=TARGET.name)
            symbols = (out / (entry.stem + '.symbols.txt')).read_text().splitlines()

            def resolve(name):
                address, = (int(parts[0], 16) for line in symbols
                            if len(parts := line.split()) == 3 and parts[2].endswith('_$$_' + name.upper()))
                return address

            with watch(arm, locations(resolve)) as trace:
                values, _ = arm.execute_target(out, entry.stem, len(RESULTS), MARKER, TARGET)
            assert values == RESULTS, (profile, values)
            report['profiles'][profile] = {'values': values, 'trace': trace, 'binSha256': result['sha256'],
                                          'disassemblySha256': sha(out / (entry.stem + '.disasm.txt'))}
        report['GOZ-Shuttle'] = import_project()
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
