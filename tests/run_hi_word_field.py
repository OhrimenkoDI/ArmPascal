"""Compare a local Word-field assignment and trace its exact byte writes."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
from unittest.mock import patch

import apc
import arm_emulator as arm
import compare_targets as native
import run_record_strings as native_execution
from compat.corpus import sha
from compat.targets import TARGETS
from emulator_version import engine_info
from unicorn import UC_HOOK_MEM_WRITE

ROOT = Path(__file__).resolve().parents[1]
CASES = [(0xABCD,0x1234,0x3001,0x4002), (0x00FF,0xFF00,0x50AA,0x60BB),
         (0xFF42,0xA5FF,0x70CC,0x80DD), (0xFFFE,0x8000,0x90EE,0xA0FF)]


@contextmanager
def watch_record(emulator, probe_address, expected_writes):
    original = emulator.Uc
    writes = []

    def factory(*args):
        cpu = original(*args)
        run = cpu.emu_start
        field_address = None

        def watch(uc, access, addr, width, value, user):
            nonlocal field_address
            if addr == probe_address and width == 4:
                field_address = value or None
                if field_address is not None:
                    writes.append([])
            elif field_address is not None and addr+width > field_address-2 and addr < field_address+4:
                writes[-1].append((addr-field_address,width,value))

        def start(*args, **kwargs):
            cpu.hook_add(UC_HOOK_MEM_WRITE, watch)
            return run(*args, **kwargs)

        cpu.emu_start = start
        return cpu

    with patch.object(emulator, 'Uc', factory):
        yield writes
    assert writes == expected_writes, writes


def main(selector, native_only):
    source = ROOT / 'tests/fixtures' / f'{selector.title()}WordFieldProbe.mpas'
    work = ROOT / 'build' / f'legacy-{selector}-word-field'
    offset = int(selector == 'hi')
    marker = 0x600D007F if offset else 0x600D0080
    shift = offset * 8
    mask = 0xFF << shift
    expected, expected_writes = [], []
    for before,incoming,left,right in CASES:
        value = (incoming >> (8-shift)) & 0xFF
        expected.extend(((before & ~mask) | (value << shift), left, right, 6))
        expected_writes.append([(offset,1,value)])

    native.WORK = work/'native'
    report = {'sourceSha256': sha(source), 'selector': selector, 'emulator': engine_info(), 'targets': {}}
    for name in ('STM32F767ZI','STM32F401RC'):
        target = TARGETS[name]
        compiler = native.prepare_native(target)
        out, built = native.build_native(compiler, target, source, [])
        probe_address = next(s['address'] for s in built['symbols'] if s['name']=='_ProbeAddress')
        with watch_record(native_execution, probe_address, expected_writes) as writes:
            values, stats = native_execution.native_values(out, built, target, compiler, source.stem,
                                                           len(expected), marker, include_stats=True)
        assert values == expected, (name, values)
        report['targets'][name] = {'nativeValues': values, 'nativeWrites': writes, 'nativeBinSha256': built['sha256'],
                                   'nativeListingSha256': sha(out/(source.stem+'.lst')),
                                   'nativeInputs': built['inputHashes'], 'nativeExecution': stats, 'profiles': {}}
        print(name, 'mPARM', values, flush=True)
        if native_only:
            continue
        for profile in ('debug', 'release'):
            out = work/name/profile
            result = apc.build(source, [], out, profile, target=name)
            symbols = (out/(source.stem+'.symbols.txt')).read_text(encoding='ascii').splitlines()
            probe_address = next(int(fields[0],16) for line in symbols if len(fields := line.split()) == 3
                                 and fields[2].endswith('_$$_PROBEADDRESS'))
            with watch_record(arm, probe_address, expected_writes) as writes:
                values, _ = arm.execute_target(out, source.stem, len(expected), marker, target)
            assert values == expected, (name, profile, values)
            report['targets'][name]['profiles'][profile] = {'values': values, 'writes': writes,
                                                           'binSha256': result['sha256'],
                                                           'disasmSha256': sha(out/(source.stem+'.disasm.txt'))}
            print(name, profile, 'four one-byte writes, six-byte layouts and adjacent fields passed', flush=True)
    report['status'] = 'passed'
    (work / ('native.json' if native_only else 'results.json')).write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--selector', choices=('hi', 'lo'), default='hi')
    parser.add_argument('--native-only', action='store_true')
    arguments = parser.parse_args()
    main(arguments.selector, arguments.native_only)
