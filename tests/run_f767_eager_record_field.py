"""Verify eager unsigned record comparisons and a named F767 RAM sbit."""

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
from unicorn import UC_HOOK_MEM_READ


WORK = native.ROOT / 'build/goz-shuttle-field-predicate'
TARGET = get_target('STM32F767ZI')
MARKER = 0x600D00A3
CASES = [(0, 0), (0, 4), (1, 0), (1, 4), (0x80000000, 4), (0xFFFFFFFF, 4)]
EXPECTED = [int(left > 0 and bool(right & 4)) for left, right in CASES]
EXPECTED_READS = [item for left, right in CASES
                  for item in [('Available', 4, left), ('SourceInputWord', 4, right)]]


def fixtures():
    folder = WORK / 'inputs'
    folder.mkdir(parents=True, exist_ok=True)
    body = '\n'.join(f'''  GateState.Available:=${left:08X};
  SourceInputWord:=${right:08X};
  if (GateState.Available>0) and (SourceInputBit=1) then Results[{index}]:=1 else Results[{index}]:=0;'''
                     for index, (left, right) in enumerate(CASES))
    sources = {
        'UnsignedGateData.mpas': '''unit UnsignedGateData;
type GateRecord = record
  Padding:Word;
  Available:DWord;
end;
var GateState:GateRecord;
    SourceInputWord:DWord;
    SourceInputBit:sbit at SourceInputWord.B2;
implementation
end.
''',
        'UnsignedGateProbe.mpas': f'''program UnsignedGateProbe;
uses UnsignedGateData;
var Results:array[0..{len(CASES)}] of DWord;
begin
{body}
  Results[{len(CASES)}]:=${MARKER:08X};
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
    return folder / 'UnsignedGateProbe.mpas', folder / 'UnsignedGateData.mpas'


@contextmanager
def watch_reads(emulator, record, source):
    watched = {record + 4: 'Available', source: 'SourceInputWord'}
    original = emulator.Uc
    reads = []

    def factory(*args):
        cpu = original(*args)
        execute = cpu.emu_start

        def hook(uc, _operation, address, width, _value, _user):
            if address in watched:
                reads.append((watched[address], width, int.from_bytes(uc.mem_read(address, width), 'little')))

        def start(*args, **kwargs):
            cpu.hook_add(UC_HOOK_MEM_READ, hook)
            return execute(*args, **kwargs)

        cpu.emu_start = start
        return cpu

    with patch.object(emulator, 'Uc', factory):
        yield reads
    assert reads == EXPECTED_READS, reads


def run_native(entry, unit):
    with patch.object(native, 'WORK', WORK / 'native'):
        compiler = native.prepare_native(TARGET)
        out, result = native.build_native(compiler, TARGET, entry, [unit])
        symbols = {row['name']: row['address'] for row in result['symbols']}
        with watch_reads(native_execution, symbols['_GateState'], symbols['_SourceInputWord']) as reads:
            values = native_execution.native_values(out, result, TARGET, compiler, entry.stem, len(CASES), MARKER)
    assert values == EXPECTED, values
    return {'values': values, 'reads': reads, 'binSha256': result['sha256'],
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
        assert 'G3D.mpas(196,13)' not in result['diagnostic'] or error.code != 'MP022', result
    else:
        result = {'status': built['status']}
    assert [verify_snapshot(path) for path in (project, includes)] == snapshots
    result['inputCounts'] = [len(item['files']) for item in snapshots]
    result['projectSha256'] = sha(project / 'G3D.mppar')
    return result


def main():
    entry, unit = fixtures()
    report = {'sourceSha256': {path.name: sha(path) for path in (entry, unit)},
              'target': TARGET.name, 'mPARM': run_native(entry, unit), 'profiles': {}, 'hardwareTested': False}
    for profile in ('debug', 'release'):
        out = WORK / profile
        result = apc.build(entry, [unit], out, profile, target=TARGET.name)
        symbols = (out / (entry.stem + '.symbols.txt')).read_text().splitlines()
        locations = []
        for name in ('GATESTATE', 'SOURCEINPUTWORD'):
            address, = (int(parts[0], 16) for line in symbols
                        if len(parts := line.split()) == 3 and parts[2].endswith('_$$_' + name))
            locations.append(address)
        with watch_reads(arm, *locations) as reads:
            values, _ = arm.execute_target(out, entry.stem, len(CASES), MARKER, TARGET)
        assert values == EXPECTED, (profile, values)
        report['profiles'][profile] = {'values': values, 'reads': reads, 'binSha256': result['sha256'],
                                      'disassemblySha256': sha(out / (entry.stem + '.disasm.txt'))}
    report['GOZ-Shuttle'] = import_project()
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
