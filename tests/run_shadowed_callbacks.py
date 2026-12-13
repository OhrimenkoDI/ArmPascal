"""Trace a global or imported callback hidden inside a routine by a same-named local."""
from pathlib import Path
import sys, json, re
from unittest.mock import patch
from hashlib import sha256
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests'),str(ROOT/'tmp/testdeps')]
import apc, compare_targets as legacy
from run_record_strings import native_values
from run_callback_groups import TARGETS
from arm_emulator import execute_target
from compat.targets import get_target
WORK=ROOT/'build/shadow-1122'
MARKER=0x600D1122
NAME='ShadowFn'
TYPE="""type TPick=function(P:^Byte):Byte;
"""
DECL="""var ActiveFn:^TPick;
"""
MAIN="""program ShadowFn;
%svar Cell:Byte;
    Results:array[0..6] of DWord;

function Reader(P:^Byte):Byte;
begin
  Result:=P^+11;
end;

%s
begin
  ActiveFn:=@Reader;
  Cell:=19;
  Results[0]:=ActiveFn^(@Cell);
  Results[1]:=LocalPick(@Cell);
  Results[2]:=Cell;
  Results[3]:=ActiveFn^(@Cell);
  Results[4]:=LocalPick(@Cell);
  Results[5]:=ActiveFn^(@Cell);
  Results[6]:=$600D1122;
  while true do;
end.
"""
BODY="""function LocalPick(P:^Byte):Byte;
var ActiveFn:^Byte;
begin
  ActiveFn:=P;
  ActiveFn^:=ActiveFn^+7;
  Result:=ActiveFn^;
end;
"""
EXPECTED=[30,26,26,37,33,44]
def prepare(direction, mode):
    body=BODY
    if mode=='formal':
        body=body.replace('(P:^Byte):Byte;\nvar ActiveFn:^Byte;', '(ActiveFn:^Byte):Byte;').replace('  ActiveFn:=P;\n','')
    elif mode=='scalar':
        body=body.replace('ActiveFn:^Byte;', 'ActiveFn:Byte;').replace('ActiveFn:=P;', 'ActiveFn:=P^;').replace('ActiveFn^','ActiveFn').replace('Result:=ActiveFn;', 'P^:=ActiveFn;\n  Result:=ActiveFn;')
    elif mode=='localcb':
        body="""function LocalReader(P:^Byte):Byte;
begin
  P^:=P^+7;
  Result:=P^;
end;

function LocalPick(P:^Byte):Byte;
var ActiveFn:^TPick;
begin
  ActiveFn:=@LocalReader;
  Result:=ActiveFn^(P);
end;
"""
    unit='unit Holder;\n'+TYPE+DECL+'implementation\nend.\n'
    files={NAME:MAIN%((TYPE+DECL if direction=='global' else 'uses Holder;\n'),body)}
    if direction=='import':
        files['Holder']=unit
    paths=[]
    for name,text in files.items():
        path=WORK/'inputs'/direction/mode/(name+'.mpas')
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(text.replace('\n','\r\n').encode())
        paths.append(path)
    return paths

def digest(source):
    return sha256(source.read_bytes()).hexdigest()


def vendor(target, direction, mode, files):
    device = legacy.native_config(target)[0]
    if device == 'STM32H723ZG' and not (legacy.sizes.IDE/'Defs'/(device+'.mlk')).is_file():
        return dict(skipped='No STM32H723ZG.mlk')
    with patch.object(legacy, 'WORK', WORK/'native'/target.name/direction/mode):
        compiler = legacy.prepare_native(target)
        out, meta = legacy.build_native(compiler, target, files[0], files[1:])
    for source in files:
        assert digest(out/source.name) == digest(source)
    values = native_values(out, meta, target, compiler, NAME, len(EXPECTED), MARKER)
    assert values == EXPECTED, (mode, direction, target.name, values)
    return dict(device=device, sha256=meta['sha256'], compiler=digest(compiler/'mPARM.exe'),
                checks=len(values))


def trace(out, target, mode):
    from unicorn import Uc, UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0
    symbols = {row[2]: int(row[0], 16) for line in (out/(NAME+'.symbols.txt')).read_text('ascii').splitlines()
               if len(row := line.split()) == 3}
    cell = symbols['U_$P$SHADOWFN_$$_CELL']
    callbacks = ['READER', 'LOCALPICK']
    if mode == 'localcb':
        callbacks.append('LOCALREADER')
    entries = {symbols['P$SHADOWFN_$$_'+f+'$PBYTE$$BYTE']: f for f in callbacks}
    visits = []
    start = Uc.emu_start

    def observe(uc, pc, size, data):
        address = uc.reg_read(UC_ARM_REG_R0)
        assert address == cell
        visits.append((entries[pc], uc.mem_read(address, 1)[0]))

    def run(cpu, *args, **kwargs):
        for pc in entries:
            cpu.hook_add(UC_HOOK_CODE, observe, begin=pc, end=pc)
        return start(cpu, *args, **kwargs)

    with patch.object(Uc, 'emu_start', run):
        values, stats = execute_target(out, NAME, len(EXPECTED), MARKER, target)
    expected = []
    for value in (19, 26):
        expected.extend((f, value) for f in callbacks)
    expected.append(('READER', 33))
    assert visits == expected and values == EXPECTED, (visits, values)
    return dict(cell=cell, entries=visits, checks=len(values))


def image(target, direction, mode, files, profile):
    out = WORK/'images'/target.name/direction/mode/profile
    meta = apc.build(files[0], files[1:], out, profile, target=target.name, legacy_cli_scope=True)
    assert meta['target'] == target.name and meta['profile'] == profile
    assert digest(out/(NAME+'.bin')) == meta['sha256']
    code = (out/(NAME+'.disasm.txt')).read_text('ascii')
    main = re.search(r'^\w+ <(?:main|PASCALMAIN)>:\n(.*?)(?:\n\n|\Z)', code, re.M | re.S)
    local = re.search(r'^\w+ <P\$SHADOWFN_\$\$_LOCALPICK\$PBYTE\$\$BYTE>:\n(.*?)(?:\n\n|\Z)', code, re.M | re.S)
    assert main and len(re.findall(r'\bblx\s+r\d+', main[1])) == 3, target.name
    assert local and len(re.findall(r'\bblx\s+r\d+', local[1])) == int(mode == 'localcb'), code[:480]
    return dict(sha256=meta['sha256'], compiler=meta['compilerSha256'], flash=meta['flashBytes'],
                ram=meta['staticRamBytes'], **trace(out, target, mode))


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    rows = {}
    inputs = {}
    for direction in ('global', 'import'):
        for mode in ('pointer', 'formal', 'scalar', 'localcb'):
            case = direction+'-'+mode
            files = prepare(direction, mode)
            inputs[case] = {p.name: digest(p) for p in files}
            for cpu in TARGETS:
                target = get_target(cpu)
                rows.setdefault(cpu, {})[case] = dict(
                    native=vendor(target, direction, mode, files),
                    debug=image(target, direction, mode, files, 'debug'),
                    release=image(target, direction, mode, files, 'release'))
    evidence = dict(hardwareTested=False, expected=EXPECTED, inputs=inputs, targets=rows)
    (WORK/'verified.json').write_bytes((json.dumps(evidence, indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
