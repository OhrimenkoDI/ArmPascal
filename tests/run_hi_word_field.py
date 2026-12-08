"""Compare a local Word-field assignment and trace its exact byte writes."""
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
WORK = ROOT / 'build/legacy-hi-word-field'
SOURCE = ROOT / 'tests/fixtures/HiWordFieldProbe.mpas'
MARKER = 0x600D007F
CASES = [(0xABCD,0x1234,0x3001,0x4002), (0x00FF,0xFF00,0x50AA,0x60BB),
         (0xFF42,0xA5FF,0x70CC,0x80DD), (0xFFFE,0x8000,0x90EE,0xA0FF)]
EXPECTED = []
for before,incoming,left,right in CASES:
    EXPECTED.extend(((before & 0xFF) | ((incoming & 0xFF) << 8), left, right, 6))
EXPECTED_WRITES = [[(1,1,incoming & 0xFF)] for _,incoming,_,_ in CASES]


@contextmanager
def watch_record(emulator, probe_address):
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
    assert writes == EXPECTED_WRITES, writes


def main():
    native.WORK = WORK/'native'
    report = {'sourceSha256': sha(SOURCE), 'emulator': engine_info(), 'targets': {}}
    for name in ('STM32F767ZI','STM32F401RC'):
        target = TARGETS[name]
        compiler = native.prepare_native(target)
        out, built = native.build_native(compiler, target, SOURCE, [])
        probe_address = next(s['address'] for s in built['symbols'] if s['name']=='_ProbeAddress')
        with watch_record(native_execution, probe_address) as writes:
            values, stats = native_execution.native_values(out, built, target, compiler, SOURCE.stem,
                                                           len(EXPECTED), MARKER, include_stats=True)
        assert values == EXPECTED, (name, values)
        report['targets'][name] = {'nativeValues': values, 'nativeWrites': writes, 'nativeBinSha256': built['sha256'],
                                   'nativeListingSha256': sha(out/(SOURCE.stem+'.lst')),
                                   'nativeInputs': built['inputHashes'], 'nativeExecution': stats, 'profiles': {}}
        for profile in ('debug', 'release'):
            out = WORK/name/profile
            result = apc.build(SOURCE, [], out, profile, target=name)
            symbols = (out/(SOURCE.stem+'.symbols.txt')).read_text(encoding='ascii').splitlines()
            probe_address = next(int(fields[0],16) for line in symbols if len(fields := line.split()) == 3
                                 and fields[2].endswith('_$$_PROBEADDRESS'))
            with watch_record(arm, probe_address) as writes:
                values, _ = arm.execute_target(out, SOURCE.stem, len(EXPECTED), MARKER, target)
            assert values == EXPECTED, (name, profile, values)
            report['targets'][name]['profiles'][profile] = {'values': values, 'writes': writes,
                                                           'binSha256': result['sha256'],
                                                           'disasmSha256': sha(out/(SOURCE.stem+'.disasm.txt'))}
            print(name, profile, 'four one-byte writes, six-byte layouts and adjacent fields passed', flush=True)
    report['status'] = 'passed'
    (WORK/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
