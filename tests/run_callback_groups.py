"""Grouped and separate byte pointers in a source-level callback across units."""
from pathlib import Path
import json
import re
import sys
from unittest.mock import patch
from hashlib import sha256

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests'), str(ROOT/'tmp/testdeps')]
import apc
import compare_targets as legacy
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values

WORK = ROOT/'build/callback-groups-1112'
NAME = 'CallbackPair'
MARKER = 0x600D1112
TYPES = """unit PairTypes;
type TPair=function(P,Q:^Byte):Byte;
     TTable=record Run:^TPair; end;
implementation
end.
"""
STORE = """unit PairStore;
uses PairTypes;
var ActiveFn:^TPair;
    Table:TTable;
implementation
end.
"""
MAIN = """program CallbackPair;
uses PairTypes,PairStore;
var Saved:^TPair;
    Left,Right:Byte;
    Results:array[0..12] of DWord;

function PairSwapBytes(P,Q:^Byte):Byte;
var V:Byte;
begin
  V:=P^;
  P^:=Q^;
  Q^:=V;
  Result:=P^;
end;

function PairMixBytes(P:^Byte;Q:^Byte):Byte;
begin
  P^:=P^ xor Q^;
  Result:=Q^;
end;

begin
  ActiveFn:=@PairSwapBytes;
  Table.Run:=ActiveFn;
  Saved:=Table.Run;
  ActiveFn:=@PairMixBytes;
  Left:=19;
  Right:=205;
  Results[0]:=SizeOf(Saved);
  Results[1]:=SizeOf(Table);
  Results[2]:=Saved^(@Left,@Right);
  Results[3]:=Left;
  Results[4]:=Right;
  Results[5]:=ActiveFn^(@Left,@Right);
  Results[6]:=Left;
  Results[7]:=Right;
  Results[8]:=Table.Run^(@Right,@Left);
  Results[9]:=Right;
  Results[10]:=ActiveFn^(@Left,@Left);
  Results[11]:=Left;
  Results[12]:=$600D1112;
  while true do;
end.
"""
EXPECTED = [4, 4, 205, 205, 19, 19, 205 ^ 19, 19, 205 ^ 19, 205 ^ 19, 0, 0]


def prepare(mode):
    paths = []
    for name, text in ((NAME, MAIN), ('PairTypes', TYPES), ('PairStore', STORE)):
        if name == 'PairTypes' and mode == 'split':
            text = text.replace('P,Q:^Byte', 'P:^Byte;Q:^Byte')
        path = WORK/'inputs'/mode/(name+'.mpas')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.replace('\n','\r\n').encode('ascii'))
        paths.append(path)
    return paths


TARGETS = ('STM32G030F6', 'STM32F103RB', 'STM32F401CC', 'STM32F401RC', 'STM32F401RE',
           'STM32F405RG', 'STM32F407VG', 'STM32F767ZI', 'STM32H743VI', 'STM32H723ZG')


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def native(files, target, mode):
    device = legacy.native_config(target)[0]
    if device == 'STM32H723ZG' and not (legacy.sizes.IDE/'Defs'/(device+'.mlk')).is_file():
        return dict(skipped='No STM32H723ZG.mlk')
    with patch.object(legacy, 'WORK', WORK/'native'/mode/target.name):
        compiler = legacy.prepare_native(target)
        out, meta = legacy.build_native(compiler, target, files[0], files[1:])
    for source in files:
        assert digest(out/source.name) == digest(source)
    values = native_values(out, meta, target, compiler, NAME, len(EXPECTED), MARKER)
    assert values == EXPECTED, (mode, target.name, values)
    return dict(device=device, sha256=meta['sha256'], compiler=digest(compiler/'mPARM.exe'),
                checks=len(values))


def trace(out, target):
    from unicorn import Uc, UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1
    symbols = {row[2]: int(row[0], 16) for line in (out/(NAME+'.symbols.txt')).read_text('ascii').splitlines()
               if len(row := line.split()) == 3}
    left = symbols['U_$P$CALLBACKPAIR_$$_LEFT']
    right = symbols['U_$P$CALLBACKPAIR_$$_RIGHT']
    entries = {symbols['P$CALLBACKPAIR_$$_'+f+'$PBYTE$PBYTE$$BYTE']: f for f in ('PAIRSWAPBYTES', 'PAIRMIXBYTES')}
    visits = []
    start = Uc.emu_start

    def observe(uc, pc, size, data):
        visits.append((entries[pc], uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)))

    def run(cpu, *args, **kwargs):
        for pc in entries:
            cpu.hook_add(UC_HOOK_CODE, observe, begin=pc, end=pc)
        return start(cpu, *args, **kwargs)

    with patch.object(Uc, 'emu_start', run):
        values, stats = execute_target(out, NAME, len(EXPECTED), MARKER, target)
    assert values == EXPECTED, (target.name, values)
    assert visits == [('PAIRSWAPBYTES', left, right), ('PAIRMIXBYTES', left, right),
                      ('PAIRSWAPBYTES', right, left), ('PAIRMIXBYTES', left, left)], visits
    return dict(left=left, right=right, entries=visits, checks=len(values), stack=stats['observedStackBytes'])


def image(files, target, mode, profile):
    out = WORK/'images'/target.name/mode/profile
    meta = apc.build(files[0], files[1:], out, profile, target=target.name, legacy_cli_scope=True)
    assert meta['target'] == target.name and meta['profile'] == profile
    assert digest(out/(NAME+'.bin')) == meta['sha256']
    code = (out/(NAME+'.disasm.txt')).read_text('ascii')
    main = re.search(r'^\w+ <(?:main|PASCALMAIN)>:\n(.*?)(?:\n\n|\Z)', code, re.M | re.S)
    assert main and len(re.findall(r'\bblx\s+r\d+', main[1])) == 4, target.name
    return dict(sha256=meta['sha256'], compiler=meta['compilerSha256'], flash=meta['flashBytes'],
                ram=meta['staticRamBytes'], **trace(out, target))


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    sources = {mode: prepare(mode) for mode in ('split', 'grouped')}
    rows = {}
    for cpu in TARGETS:
        target = get_target(cpu)
        rows[cpu] = {}
        for mode, files in sources.items():
            rows[cpu][mode] = dict(native=native(files, target, mode),
                                   debug=image(files, target, mode, 'debug'),
                                   release=image(files, target, mode, 'release'))
        for profile in ('debug', 'release'):
            assert rows[cpu]['split'][profile] == rows[cpu]['grouped'][profile], (cpu, profile)
    data = dict(hardwareTested=False, expected=EXPECTED, targets=rows,
                inputs={k: {p.name: digest(p) for p in v} for k, v in sources.items()})
    (WORK/'verified.json').write_bytes((json.dumps(data, indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
