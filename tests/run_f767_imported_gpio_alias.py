"""Compare direct imports of three F767 GPIO output aliases with mPARM."""

import argparse
from contextlib import contextmanager
import json
from unittest.mock import patch

import apc
import arm_emulator as arm
import compare_targets as native
import run_record_strings as native_execution
from compat.corpus import sha
from compat.targets import get_target
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ


WORK = native.ROOT / 'build/f767-imported-gpio-alias'
TARGET = get_target('STM32F767ZI')
MARKER = 0x600D00A6
PINS = [('Five', 0x40020C14, 15), ('Two', 0x40020414, 9), ('Three', 0x40020014, 15)]
CASES = [(0x19990001, (0x5AA50011, 0xA55A0300, 0xC33C3333), (1, 0, 1)),
         (0x19990002, (0x5AA5C011, 0xA55A0100, 0xC33C8333), (0, 1, 0))]


def expected_trace():
    trace = []
    for _, seeds, values in CASES:
        changed = []
        for (_, address, bit), seed, value in zip(PINS, seeds, values):
            word = (seed & ~(1 << bit)) | (value << bit)
            trace.extend([('read', address, 4, seed), ('write', address, 4, word)])
            changed.append(('read', address, 4, word))
        trace.extend(changed)
    return trace


TRACE = expected_trace()
EXPECTED = [value for marker, _, values in CASES for value in (marker, *values)]


def fixtures():
    folder = WORK / 'inputs'
    folder.mkdir(parents=True, exist_ok=True)
    blocks = []
    for phase, (marker, _, values) in enumerate(CASES):
        start = phase*4
        blocks.append(f'  Results[{start}]:=${marker:08X};')
        blocks.extend(f'  Output{name}:={value};' for (name, _, _), value in zip(PINS, values))
        blocks.extend(f'  Results[{start+index}]:=Output{name};' for index,(name,_,_) in enumerate(PINS,1))
    body = '\n'.join(blocks)
    sources = {
        'ImportedPinOwner.mpas': '''unit ImportedPinOwner;
var SourceFive:sbit at GPIOD_ODR.15;
    SourceTwo:sbit at GPIOB_ODR.9;
    SourceThree:sbit at GPIOA_ODR.15;
implementation
end.
''',
        'ImportedPinProbe.mpas': f'''program ImportedPinProbe;
uses ImportedPinOwner;
var OutputFive:sbit at SourceFive;
    OutputTwo:sbit at SourceTwo;
    OutputThree:sbit at SourceThree;
    Results:array[0..{len(EXPECTED)}] of DWord;
begin
{body}
  Results[{len(EXPECTED)}]:=${MARKER:08X};
  while true do;
end.
''',
    }
    for name, source in sources.items():
        path = folder / name
        data = source.replace('\n', '\r\n').encode('ascii')
        if path.exists():
            assert path.read_bytes() == data, path
        else:
            path.write_bytes(data)
    return folder / 'ImportedPinProbe.mpas', folder / 'ImportedPinOwner.mpas'


@contextmanager
def watch(emulator, results):
    original = emulator.Uc
    seeds = {marker:words for marker,words,_ in CASES}
    starts = {results+16*phase:marker for phase,(marker,_,_) in enumerate(CASES)}
    trace = []

    def factory(*args):
        cpu = original(*args)
        execute = cpu.emu_start
        active = False

        def hook(uc, operation, address, width, value, _user):
            nonlocal active
            write = operation != UC_MEM_READ
            if write and width==4 and starts.get(address)==value:
                for (_, port, _), word in zip(PINS, seeds[value]):
                    uc.mem_write(port, word.to_bytes(4, 'little'))
                active = True
            if active and 0x40020000 <= address < 0x40021C00:
                if not write:
                    value = int.from_bytes(uc.mem_read(address, width), 'little')
                trace.append(('write' if write else 'read', address, width, value))

        def start(*args, **kwargs):
            cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, hook)
            return execute(*args, **kwargs)

        cpu.emu_start = start
        return cpu

    with patch.object(emulator, 'Uc', factory):
        yield trace
    assert trace == TRACE, trace


def run_native(entry, owner):
    with patch.object(native, 'WORK', WORK / 'native'):
        compiler = native.prepare_native(TARGET)
        out, result = native.build_native(compiler, TARGET, entry, [owner])
        results = next(row['address'] for row in result['symbols'] if row['name']=='_Results')
        with watch(native_execution, results) as trace:
            values = native_execution.native_values(out, result, TARGET, compiler, entry.stem, len(EXPECTED), MARKER)
    assert values == EXPECTED, values
    return {'values': values, 'trace': trace, 'binSha256': result['sha256'],
            'listingSha256': sha(out / (entry.stem + '.lst'))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-only', action='store_true')
    args = parser.parse_args()
    entry, owner = fixtures()
    report = {'target': TARGET.name, 'sourceSha256': {path.name: sha(path) for path in (entry,owner)},
              'mPARM': run_native(entry, owner), 'profiles': {}, 'hardwareTested': False}
    if not args.native_only:
        for profile in ('debug', 'release'):
            out = WORK / profile
            result = apc.build(entry, [owner], out, profile, target=TARGET.name)
            symbols = (out / (entry.stem + '.symbols.txt')).read_text().splitlines()
            results, = (int(parts[0], 16) for line in symbols
                        if len(parts := line.split()) == 3 and parts[2].endswith('_$$_RESULTS'))
            with watch(arm, results) as trace:
                values, _ = arm.execute_target(out, entry.stem, len(EXPECTED), MARKER, TARGET)
            assert values == EXPECTED, (profile, values)
            report['profiles'][profile] = {'values': values, 'trace': trace, 'binSha256': result['sha256'],
                                          'disassemblySha256': sha(out / (entry.stem + '.disasm.txt'))}
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
