"""Check an imported ordinary RAM sbit outside a structured WITH."""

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


WORK = native.ROOT / 'build/f767-imported-ram-with-scope'
PROJECT = native.ROOT / 'legacy-snapshots/autonomy-20261206/GOZ-Shuttle'
INCLUDES = native.ROOT / 'legacy-snapshots/include-dependencies/2a0aa9370b00a96b'
PROJECT_LISTING = native.ROOT / 'legacy-snapshots/listings-20261207/GOZ-Shuttle/G3D.lst'
TARGET = get_target('STM32F767ZI')
MARKER = 0x600D00AA
START, STOP = 0x39800000, 0x39810000
CASES = [(0xA55A00FE,1),(0x5AA50011,0)]
EXPECTED = [value for i,(seed,bit) in enumerate(CASES) for value in (START+i,STOP+i,(seed & ~1)|bit)] + [73]


def fixtures(*, direct=False):
    program_name = 'RamCorrectionProbe' if direct else 'RamCorrectionTrace'
    body = []
    for i, (seed,bit) in enumerate(CASES):
        start = i*3
        body.append(f'  FlagWord:=${seed:08X};')
        read_result = f'Results[{start+2}]:=FlagWord' if direct else f'RecordWord(FlagWord,{start+2})'
        body.extend([f'  Results[{start}]:=${START+i:08X};', f'  CorrectionBit:={bit};',
                     f'  Results[{start+1}]:=${STOP+i:08X};', f'  {read_result};'])
        if i==0:
            body.append('  with FlagView do begin FlagValue:=73; end;')
    block = '\n'.join(body)
    read_word = '' if direct else ('procedure RecordWord(var Value:DWord; Index:Byte);\n'
                                   'begin Results[Index]:=Value; end;\n')
    sources = {
        'RamCorrectionOwner.mpas': '''unit RamCorrectionOwner;
var FlagWord:DWord;
    CorrectionBit:sbit at FlagWord.0;
implementation
end.
''',
        f'{program_name}.mpas': f'''program {program_name};
uses RamCorrectionOwner;
type TFlagView=record FlagValue:Word; end;
     TTagView=record Text:string[4]; end;
var FlagView:TFlagView;
    TagView:TTagView;
    Results:array[0..{len(EXPECTED)}] of DWord;
{read_word}begin
{block}
  Results[{len(EXPECTED)-1}]:=FlagView.FlagValue;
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
    return folder / f'{program_name}.mpas', folder / 'RamCorrectionOwner.mpas'


@contextmanager
def watch(emulator, results, flags):
    original = emulator.Uc
    begins = {results+12*i:START+i for i in range(len(CASES))}
    ends = {results+12*i+4:STOP+i for i in range(len(CASES))}
    trace = []

    def factory(*args):
        cpu = original(*args)
        execute = cpu.emu_start
        active = False

        def hook(uc, operation, addr, width, value, _):
            nonlocal active
            write = operation != UC_MEM_READ
            if write and width==4 and begins.get(addr)==value:
                active = True
            if write and width==4 and ends.get(addr)==value:
                active = False
            if not active:
                return
            touches_flags = addr < flags + 4 and addr + width > flags
            is_mmio = 0x40000000 <= addr < 0x60000000 or 0xE0000000 <= addr < 0xF0000000
            if touches_flags or is_mmio:
                if not write:
                    value = int.from_bytes(uc.mem_read(addr,width),'little')
                trace.append(('write' if write else 'read','flags' if addr==flags else addr,width,value))

        def start(*args, **kwargs):
            cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,hook)
            return execute(*args, **kwargs)

        cpu.emu_start = start
        return cpu

    with patch.object(emulator, 'Uc', factory):
        yield trace
    expected = [event for seed,bit in CASES
                for event in [('read','flags',4,seed),('write','flags',4,(seed & ~1)|bit)]]
    assert trace == expected, trace


def run_native(entry, owner, expected=EXPECTED, *, project_flags=False):
    label = 'native-project-flags' if project_flags else 'native'
    options = ('-SSA', '-O11111114') if project_flags else ()
    with patch.object(native, 'WORK', WORK / label):
        compiler = native.prepare_native(TARGET)
        out, result = native.build_native(compiler, TARGET, entry, [owner], options=options,
                                          libraries=['__Lib_String.emcl'])
        symbols = {row['name']:row['address'] for row in result['symbols']}
        with watch(native_execution,symbols['_Results'],symbols['_FlagWord']) as trace:
            values = native_execution.native_values(out,result,TARGET,compiler,entry.stem,len(EXPECTED),MARKER)
    assert values == expected, values
    return {'values': values,'trace': trace,'binSha256': result['sha256'],
            'listingSha256': sha(out / (entry.stem + '.lst'))}


def run_arm(entry, owner, profile):
    out = WORK / profile / entry.stem
    result = apc.build(entry, [owner], out, profile, target=TARGET.name)
    symbols = (out / (entry.stem + '.symbols.txt')).read_text().splitlines()

    def resolve(name):
        address, = (int(parts[0], 16) for line in symbols
                    if len(parts := line.split()) == 3 and parts[2].endswith('_$$_' + name))
        return address

    with watch(arm, resolve('RESULTS'), resolve('FLAGWORD')) as trace:
        values, _ = arm.execute_target(out, entry.stem, len(EXPECTED), MARKER, TARGET)
    assert values == EXPECTED, (entry.stem, profile, values)
    return {'values': values, 'trace': trace, 'binSha256': result['sha256'],
            'disassemblySha256': sha(out / (entry.stem + '.disasm.txt'))}


def import_project():
    snapshots = [verify_snapshot(path) for path in (PROJECT, INCLUDES)]
    listing_hash = sha(PROJECT_LISTING)
    try:
        built = apc.build(PROJECT/'G3D.mppar',[],WORK/'goz-shuttle','release',
                          include_dirs=[INCLUDES],fixes=['ether-address-copies'])
    except CompatibilityError as error:
        result = {'status':'stopped','diagnostic':str(error).replace(str(PROJECT),'$SNAPSHOT')}
        assert 'uTranslate.mpas(206,9)' not in result['diagnostic'] or error.code!='MP022', result
    else:
        result = {'status':built['status']}
    assert snapshots == [verify_snapshot(path) for path in (PROJECT, INCLUDES)]
    assert listing_hash == sha(PROJECT_LISTING)
    return {**result, 'listingSha256': listing_hash}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-only', action='store_true')
    args = parser.parse_args()
    entry, owner = fixtures()
    direct, _ = fixtures(direct=True)
    direct_expected = EXPECTED.copy()
    for i,(seed,_) in enumerate(CASES):
        direct_expected[i*3+2] = seed
    report = {'target':TARGET.name,'sourceSha256':{path.name:sha(path) for path in (entry,direct,owner)},
              'mPARM':run_native(entry,owner),'directReadMparm':run_native(direct,owner,direct_expected),
              'mPARMWithProjectFlags': run_native(entry, owner, project_flags=True),
              'directReadMparmWithProjectFlags': run_native(direct, owner, direct_expected, project_flags=True),
              'profiles': {}, 'directReadProfiles': {}, 'hardwareTested': False}
    if not args.native_only:
        for profile in ('debug', 'release'):
            report['profiles'][profile] = run_arm(entry, owner, profile)
            report['directReadProfiles'][profile] = run_arm(direct, owner, profile)
        report['GOZ-Shuttle'] = import_project()
    assert report['sourceSha256'] == {path.name: sha(path) for path in (entry, direct, owner)}
    (WORK/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
