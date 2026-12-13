"""Cross-unit qualified callback declarations and calls in the source adapter."""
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

WORK = ROOT/'build/qualified-1112'
NAME = 'Qualified'
MARKER = 0x600D1112
TYPES = """unit HookTypes;
type TSelect=function(P:^Byte; N:Word):Byte;
implementation
end.
"""
STORE = """unit HookStore;
uses HookTypes;
var ActiveFn:^HookTypes.TSelect;
implementation
end.
"""
MAIN = """program Qualified;
uses HookTypes,HookStore;
var Saved:^HookTypes.TSelect;
    Cell:Byte;
    Results:array[0..6] of DWord;

function Upper(P:^Byte; N:Word):Byte;
begin
  P^:=N and 255;
  Result:=N shr 8;
end;

function Lower(P:^Byte; N:Word):Byte;
begin
  P^:=N shr 8;
  Result:=N and 255;
end;

begin
  HookStore.ActiveFn:=@Upper;
  Saved:=HookStore.ActiveFn;
  HookStore.ActiveFn:=@Lower;
  Results[0]:=SizeOf(Saved);
  Results[1]:=Saved^(@Cell,$1234);
  Results[2]:=Cell;
  Results[3]:=HookStore.ActiveFn^(@Cell,$5678);
  Results[4]:=Cell;
  Results[5]:=SizeOf(HookStore.ActiveFn);
  Results[6]:=$600D1112;
  while true do;
end.
"""
EXPECTED = [4, 0x12, 0x34, 0x78, 0x56, 4]


def prepare(mode):
    paths = []
    for name, text in ((NAME, MAIN), ('HookTypes', TYPES), ('HookStore', STORE)):
        if mode not in ('both', 'types'):
            text = text.replace('HookTypes.', '')
        if mode not in ('both', 'variables'):
            text = text.replace('HookStore.', '')
        path = WORK/'inputs'/mode/(name+'.mpas')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.replace('\n','\r\n').encode('ascii'))
        paths.append(path)
    return paths


def check_vendor(files, mode, target):
    with patch.object(legacy, 'WORK', WORK/'vendor'/mode):
        compiler = legacy.prepare_native(target)
        fingerprint = sha256((compiler/'mPARM.exe').read_bytes()).hexdigest()
        try:
            out, meta = legacy.build_native(compiler, target, files[0], files[1:])
        except RuntimeError as err:
            if mode == 'plain':
                raise
            pattern = ('303\t20/3\tQualified.mpas\tIdentifier "HookStore" was not declared'
                       if mode == 'variables' else '337\t3/15\tHookStore.mpas\tUnknown type "HookTypes"')
            assert pattern in str(err), str(err)[-600:]
            return dict(compiler=fingerprint, error=pattern)
    assert mode == 'plain', mode
    values = native_values(out, meta, target, compiler, NAME, len(EXPECTED), MARKER)
    assert values == EXPECTED
    return dict(compiler=fingerprint, sha256=meta['sha256'], values=values)


def check_apc(files, mode, target, profile, legacy_scope):
    scope = 'project' if legacy_scope else 'explicit'
    out = WORK/'images'/scope/mode/profile
    try:
        meta = apc.build(files[0], files[1:], out, profile, target=target.name, legacy_cli_scope=legacy_scope)
    except apc.CompatibilityError as err:
        if mode == 'plain':
            raise
        assert err.code == 'MP018' and 'Unit-qualified' in err.message, err
        assert (Path(err.path).name, err.line, err.column) == (
            ('Qualified.mpas', 20, 13) if mode == 'variables' else ('Qualified.mpas', 3, 22))
        assert not (out/'build-result.json').exists()
        return dict(error=str(err).replace(str(files[0].parent), '<inputs>'))
    assert mode == 'plain'
    assert sha256((out/(NAME+'.bin')).read_bytes()).hexdigest() == meta['sha256']
    code = (out/(NAME+'.disasm.txt')).read_text('ascii')
    main = re.search(r'^\w+ <(?:main|PASCALMAIN)>:\n(.*?)(?:\n\n|\Z)', code, re.M | re.S)
    assert main and len(re.findall(r'\bblx\s+r\d+', main[1])) == 2
    values, _ = execute_target(out, NAME, len(EXPECTED), MARKER, target)
    assert values == EXPECTED
    return dict(compiler=meta['compilerSha256'], sha256=meta['sha256'], values=values)


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    rows = {}
    target = get_target('STM32F401CC')
    for mode in ('plain', 'types', 'variables', 'both'):
        files = prepare(mode)
        rows[mode] = dict(inputs={p.name: sha256(p.read_bytes()).hexdigest() for p in files},
                          native=check_vendor(files, mode, target))
        for profile in ('debug', 'release'):
            for scope in ('project', 'explicit'):
                rows[mode][profile+'-'+scope] = check_apc(files, mode, target, profile, scope == 'project')
            assert rows[mode][profile+'-project'] == rows[mode][profile+'-explicit']
    evidence = dict(target=target.name, hardwareTested=False, results=rows)
    (WORK/'verified.json').write_bytes((json.dumps(evidence, indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
