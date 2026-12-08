"""Verify direct and negated IF predicates on named F767 RAM sbit aliases."""
from contextlib import contextmanager
import json
from pathlib import Path
from unittest.mock import patch

import apc
import arm_emulator as arm
import compare_targets as native
import run_record_strings as native_execution
from compat.corpus import sha, verify_snapshot
from compat.frontend import CompatibilityError
from compat.targets import TARGETS
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'build/legacy-ram-predicate'
SOURCE = ROOT / 'tests/fixtures/RamPredicateProbe.mpas'
UNIT = ROOT / 'tests/fixtures/RamPredicateStorage.mpas'
TARGET = TARGETS['STM32F767ZI']
MARKER = 0x600D0083
FIXED_ADDRESS = 0x2000F004
EXPECTED = [0,0,1,1,1,1,0,0]
EPOCHS = [(0x01234567,0x07654321), (0x81234567,0x07654301)]
TRACE = []
for ordinary, fixed in EPOCHS:
    TRACE.extend([('write','ordinary',0,4,ordinary), ('write','fixed',0,4,fixed)])
    TRACE.extend([('read','ordinary',0,4,ordinary), ('read','fixed',0,4,fixed)] * 2)


@contextmanager
def watch_predicates(emulator, addresses):
    original = emulator.Uc
    trace = []

    def factory(*args):
        cpu = original(*args)
        run = cpu.emu_start
        active = False

        def watch(uc, access, addr, width, value, user):
            nonlocal active
            if access != UC_MEM_READ and addr == addresses['ordinary'] and width == 4 and value == EPOCHS[0][0]:
                active = True
            if not active:
                return
            for name,base in addresses.items():
                if base <= addr < base+4:
                    operation = 'read' if access == UC_MEM_READ else 'write'
                    if access == UC_MEM_READ:
                        value = int.from_bytes(uc.mem_read(addr,width),'little')
                    trace.append((operation,name,addr-base,width,value & ((1 << (width*8))-1)))

        def start(*args, **kwargs):
            cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, watch)
            return run(*args, **kwargs)

        cpu.emu_start = start
        return cpu

    with patch.object(emulator, 'Uc', factory):
        yield trace
    assert trace == TRACE, trace


def aero_attempt():
    snapshot = ROOT/'legacy-snapshots/autonomy-20261206/Aero15t'
    include = ROOT/'legacy-snapshots/include-dependencies/3ce0184da6850537'
    files = verify_snapshot(snapshot)
    include_files = verify_snapshot(include)
    project = snapshot/'Aero15t.mppar'
    model = snapshot/'Model/uModelData.mpas'
    hashes = {x['path']:x['sha256'] for x in files['files']}
    for path in (project,model):
        assert sha(path) == hashes[path.relative_to(snapshot).as_posix()]
    try:
        built = apc.build(project,[model],WORK/'aero-explicit','release',include_dirs=[include],
                          fixes=['ether-address-copies'])
    except CompatibilityError as error:
        diagnostic = str(error).replace(str(snapshot),'$SNAPSHOT')
        assert 'uTranslate.mpas(176,12)' not in diagnostic or error.code != 'MP022', diagnostic
        outcome = {'status':'stopped','diagnostic':diagnostic}
    else:
        outcome = {'status':built['status']}
    assert verify_snapshot(snapshot) == files and verify_snapshot(include) == include_files
    return {**outcome, 'projectSha256':sha(project), 'unitSha256':sha(model), 'snapshotsVerified':True}


def main():
    native.WORK = WORK/'native'
    compiler = native.prepare_native(TARGET)
    out, built = native.build_native(compiler,TARGET,SOURCE,[UNIT])
    symbols = {row['name']:row['address'] for row in built['symbols']}
    addresses = {'ordinary':symbols['_OrdinaryWord'], 'fixed':symbols['_FixedWord']}
    assert addresses['fixed'] == FIXED_ADDRESS
    with watch_predicates(native_execution,addresses) as trace:
        values, stats = native_execution.native_values(out,built,TARGET,compiler,SOURCE.stem,len(EXPECTED),MARKER,
                                                       include_stats=True)
    assert values == EXPECTED, values
    report = {'sourceSha256':{p.name:sha(p) for p in (SOURCE,UNIT)}, 'profiles':{},
              'native': {'values':values, 'trace':trace, 'addresses':addresses, 'instructions':stats['executedInstructions'],
                         'binSha256':built['sha256'], 'listingSha256':sha(out/(SOURCE.stem+'.lst')),
                         'inputs':built['inputHashes']}}
    for profile in ('debug','release'):
        out = WORK/profile
        result = apc.build(SOURCE,[UNIT],out,profile,target=TARGET.name)
        symbols_file = out/(SOURCE.stem+'.symbols.txt')
        ordinary, = (int(parts[0],16) for line in symbols_file.read_text().splitlines()
                     if len(parts:=line.split()) == 3 and parts[2].endswith('_$$_ORDINARYWORD'))
        addresses = {'ordinary':ordinary, 'fixed':FIXED_ADDRESS}
        with watch_predicates(arm,addresses) as trace:
            values, stats = arm.execute_target(out,SOURCE.stem,len(EXPECTED),MARKER,TARGET,inspect_dtcm=True)
        assert values == EXPECTED and stats['dtcmWrites'] == [(FIXED_ADDRESS,4,fixed) for _,fixed in EPOCHS]
        code = (out/'generated'/(SOURCE.stem+'.pas')).read_text(encoding='utf-8')
        assert code.count('APCReadRAMBit(')==4 and code.count(' = 0) then')==2 and code.count(' <> 0) then')==2
        report['profiles'][profile] = {'values':values,'trace':trace,'addresses':addresses,
                                      'binSha256':result['sha256'], 'disasmSha256':sha(out/(SOURCE.stem+'.disasm.txt'))}
        print(TARGET.name,profile,'8 reads in order, 4 explicit stores and all branches passed',flush=True)
    report['Aero15t'] = aero_attempt()
    report['status'] = 'passed'
    (WORK/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print('Aero15t',report['Aero15t'],flush=True)


if __name__ == '__main__':
    main()
