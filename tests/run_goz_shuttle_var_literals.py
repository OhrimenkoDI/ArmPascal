"""Verify writable VAR literal temporaries outside bounded WITH scopes."""

import argparse
import json
from unittest.mock import patch

import apc
from arm_emulator import execute_target
from audit_goz_shuttle_var_literals import MATCHER, SOURCE, WORK, cases, source_sites
from audit_shuttle_mainvar import LISTING, LISTING_SHA, PROJECT, TARGET
import compare_targets as native
from compat.corpus import sha, verify_snapshot
from run_goz_shuttle_dtcm_profile import write_fixture
from run_record_strings import native_values
import run_var_string_literal as legacy


MARKER = legacy.MARKER
EXPECTED = legacy.EXPECTED + [64, 144, 13]


def fixture():
    with patch.object(legacy, 'WORK', WORK / 'baseline-fixtures'):
        old, _, owner = legacy.fixtures()
    inputs = WORK / 'inputs'
    inputs.mkdir(parents=True, exist_ok=True)
    entry, unit = inputs / 'ShuttleVarLiteralProbe.mpas', inputs / owner.name
    write_fixture(unit, owner.read_text(encoding='ascii'))
    caller = old.read_text(encoding='ascii').replace('program LiteralProbe;', 'program ShuttleVarLiteralProbe;')
    caller = caller.replace('var Results:array[0..11] of DWord;',
        'type TScope=record Count:Word; end;\nvar Results:array[0..14] of DWord;')
    caller = caller.replace('InputText:string[8]; Value:byte;',
        '''InputText:string[8]; Value:byte;
    ScopeProbe:TScope; Sum:DWord;
function Sink(Incoming:char):byte;
begin
  Result:=Byte(Incoming);
  Sum:=Sum+Byte(Incoming);
end;
procedure Cmd(var Text:string);
var I,L:integer;
begin
  I:=0;
  while Text[I]>0 do begin
    Sink(Text[I]); Inc(I);
  end;
  Sink(#13);
end;''')
    caller = caller.replace("  InputText:='EHLO!';", "  with ScopeProbe do begin Count:=64; end;\n  InputText:='EHLO!';")
    caller = caller.replace('  Results[11]:=$600D0076;', '''  Results[11]:=ScopeProbe.Count;
  Cmd('AB'); Results[12]:=Sum;
  Sum:=0; Cmd(''); Results[13]:=Sum;
  Results[14]:=$600D0076;''')
    write_fixture(entry, caller)
    return entry, unit


def run_native(entry, unit):
    with patch.object(native, 'WORK', WORK / 'native'):
        compiler = native.prepare_native(TARGET)
        out, result = native.build_native(compiler, TARGET, entry, [unit], libraries=['__Lib_String.emcl'])
    values = native_values(out, result, TARGET, compiler, entry.stem, len(EXPECTED), MARKER)
    assert values == EXPECTED, values
    return {'values': values, 'binSha256': result['sha256']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-only', action='store_true')
    args = parser.parse_args()
    snapshot = verify_snapshot(PROJECT)
    entry, unit = fixture()
    hashes = {path.name: sha(path) for path in (SOURCE, MATCHER, entry, unit)}
    report = {'target': TARGET.name, 'hardwareTested': False,
              'archiveCaseCount': len(cases()), 'archiveSites': source_sites(), 'sourcesSha256': hashes,
              'profiles': {'mPARM': run_native(entry, unit)}}
    if not args.native_only:
        for profile in ('debug', 'release'):
            out = WORK / profile
            result = apc.build(entry, [unit], out, profile, target=TARGET.name)
            values, _ = execute_target(out, entry.stem, len(EXPECTED), MARKER, TARGET)
            assert values == EXPECTED, (profile, values)
            report['profiles'][profile] = {'values': values, 'binSha256': result['sha256']}
    assert snapshot == verify_snapshot(PROJECT) and sha(LISTING) == LISTING_SHA
    assert hashes == {path.name: sha(path) for path in (SOURCE, MATCHER, entry, unit)}
    (WORK / ('native.json' if args.native_only else 'results.json')).write_text(
        json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(f'{len(EXPECTED)} matching values per profile: ' + ', '.join(report['profiles']))


if __name__ == '__main__':
    main()
