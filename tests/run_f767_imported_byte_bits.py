"""Check byte-width stores to an imported scalar and source-read order."""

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


WORK = native.ROOT / 'build/f767-imported-byte-bits'
TARGET = get_target('STM32F767ZI')
MARKER = 0x600D00A1
EXPECTED = [0x2B, 0x11, 0x22]
TRACE = [
    ('write', 'SourceWord', 4, 0x01000000), ('write', 'ProbeCell', 1, 0xAA),
    ('read', 'SourceWord', 4, 0x01000000), ('read', 'ProbeCell', 1, 0xAA), ('write', 'ProbeCell', 1, 0xAA),
    ('write', 'SourceWord', 4, 0x81000000),
    ('read', 'SourceWord', 4, 0x81000000), ('read', 'ProbeCell', 1, 0xAA), ('write', 'ProbeCell', 1, 0xAB),
    ('read', 'SourceWord', 4, 0x81000000), ('read', 'ProbeCell', 1, 0xAB), ('write', 'ProbeCell', 1, 0xAB),
    ('write', 'SourceWord', 4, 0x01000000),
    ('read', 'SourceWord', 4, 0x01000000), ('read', 'ProbeCell', 1, 0xAB), ('write', 'ProbeCell', 1, 0x2B),
    ('read', 'ProbeCell', 1, 0x2B),
]


def fixtures():
    sources = {
        'ImportedByteData.mpas': '''unit ImportedByteData;
var SourceWord:dword;
    SourceBit:sbit at SourceWord.B31;
    GuardLeft:byte;
    ProbeCell:byte;
    GuardRight:byte;
implementation
end.
''',
        'ImportedByteProbe.mpas': f'''program ImportedByteProbe;
uses ImportedByteData;
var Results:array[0..{len(EXPECTED)}] of DWord;
begin
  GuardLeft:=$11;
  GuardRight:=$22;
  SourceWord:=$01000000;
  ProbeCell:=$AA;
  ProbeCell.0:=SourceBit;
  SourceWord:=$81000000;
  ProbeCell.0:=SourceBit;
  ProbeCell.7:=SourceBit;
  SourceWord:=$01000000;
  ProbeCell.7:=SourceBit;
  Results[0]:=ProbeCell;
  Results[1]:=GuardLeft;
  Results[2]:=GuardRight;
  Results[{len(EXPECTED)}]:=${MARKER:08X};
  while true do;
end.
''',
    }
    folder = WORK / 'inputs'
    folder.mkdir(parents=True, exist_ok=True)
    for name, source in sources.items():
        path = folder / name
        data = source.replace('\n', '\r\n').encode('ascii')
        if path.exists():
            assert path.read_bytes() == data, path
        else:
            path.write_bytes(data)
    return folder / 'ImportedByteProbe.mpas', folder / 'ImportedByteData.mpas'


@contextmanager
def watch(emulator, addresses):
    original = emulator.Uc
    trace = []

    def factory(*args):
        cpu = original(*args)
        run = cpu.emu_start
        active = False

        def hook(uc, access, address, width, value, user):
            nonlocal active
            write = access != UC_MEM_READ
            if write and address == addresses['SourceWord'] and width == 4 and value == 0x01000000:
                active = True
            if active and address in names:
                if not write:
                    value = int.from_bytes(uc.mem_read(address, width), 'little')
                trace.append(('write' if write else 'read', names[address], width, value))

        def start(*args, **kwargs):
            cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, hook)
            return run(*args, **kwargs)

        cpu.emu_start = start
        return cpu

    names = {value: key for key, value in addresses.items()}
    with patch.object(emulator, 'Uc', factory):
        yield trace
    assert trace == TRACE, trace


def run_native(entry, unit):
    with patch.object(native, 'WORK', WORK / 'native'):
        compiler = native.prepare_native(TARGET)
        out, result = native.build_native(compiler, TARGET, entry, [unit])
        symbols = {row['name']: row['address'] for row in result['symbols']}
        addresses = {name: symbols['_' + name] for name in ('SourceWord', 'ProbeCell')}
        with watch(native_execution, addresses) as trace:
            values = native_execution.native_values(out, result, TARGET, compiler, entry.stem, len(EXPECTED), MARKER)
    assert values == EXPECTED, values
    return {'values': values, 'trace': trace, 'addresses': addresses, 'binSha256': result['sha256'],
            'listingSha256': sha(out / (entry.stem + '.lst'))}


def aero_attempt():
    snapshot = native.ROOT / 'legacy-snapshots/autonomy-20261206/Aero15t'
    includes = native.ROOT / 'legacy-snapshots/include-dependencies/3ce0184da6850537'
    before = [verify_snapshot(path) for path in (snapshot, includes)]
    units = [snapshot / name for name in ('Model/uModelData.mpas', 'Libs/uGeometry.mpas')]
    try:
        built = apc.build(snapshot / 'Aero15t.mppar', units, WORK / 'aero', 'release',
                          include_dirs=[includes], fixes=['ether-address-copies'])
    except CompatibilityError as error:
        result = {'status': 'stopped', 'diagnostic': str(error).replace(str(snapshot), '$SNAPSHOT')}
        assert 'uMainCycle.mpas(72,3)' not in result['diagnostic'] or error.code != 'MP022', result
    else:
        result = {'status': built['status']}
    assert [verify_snapshot(path) for path in (snapshot, includes)] == before
    result['inputSha256'] = {path.name: sha(path) for path in units}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-only', action='store_true')
    args = parser.parse_args()
    entry, unit = fixtures()
    report = {'target': TARGET.name, 'sourceSha256': {path.name: sha(path) for path in [entry, unit]},
              'hardwareTested': False, 'mPARM': run_native(entry, unit), 'profiles': {}}
    if not args.native_only:
        for profile in ('debug', 'release'):
            out = WORK / profile
            result = apc.build(entry, [unit], out, profile, target=TARGET.name)
            symbols = (out / (entry.stem + '.symbols.txt')).read_text().splitlines()
            addresses = {}
            for name in ('SourceWord', 'ProbeCell'):
                addresses[name], = (int(parts[0], 16) for line in symbols
                                    if len(parts := line.split()) == 3 and parts[2].endswith('_$$_' + name.upper()))
            with watch(arm, addresses) as trace:
                values, _ = arm.execute_target(out, entry.stem, len(EXPECTED), MARKER, TARGET)
            assert values == EXPECTED, (profile, values)
            report['profiles'][profile] = {'values': values, 'trace': trace, 'addresses': addresses,
                                          'binSha256': result['sha256'],
                                          'disasmSha256': sha(out / (entry.stem + '.disasm.txt'))}
        report['Aero15t'] = aero_attempt()
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
