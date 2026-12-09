"""Check native and ARM Char value parameters outside bounded WITH scopes."""

import argparse
import json
from unittest.mock import patch

import apc
from arm_emulator import execute_target
from audit_goz_shuttle_trans485 import SOURCE, WORK, archive_cases
from audit_shuttle_mainvar import LISTING, LISTING_SHA, PROJECT, TARGET
import compare_targets as native
from compat.corpus import sha, verify_snapshot
from run_goz_shuttle_dtcm_profile import write_fixture
from run_record_strings import native_values


MARKER = 0x600D00BA
EXPECTED = [255, 0, 255, 90, 1, 2, 0, 1, 3, 0, 13, 2, 255, 255, 255, 88, 0, 1, 0, 3, 1]


def fixture():
    folder = WORK / 'inputs'
    folder.mkdir(parents=True, exist_ok=True)
    entry = folder / 'ShuttleCharScopeProbe.mpas'
    receiver, wire = folder / 'ProbeReceiver.mpas', folder / 'ProbeWire.mpas'
    write_fixture(wire, '''unit ProbeWire;
var DispSt:string[6000];
implementation
end.
''')
    write_fixture(receiver, '''unit ProbeReceiver;
uses ProbeWire;
procedure Run;
function ReadValue(Index:word):dword;
function Trans485(byterw:char):byte;
implementation
const LengthResiveBuf=6000;
type TScope=record Count:Word; end;
var Arh:string[6001];
    State, Last:byte;
    Values:array[0..20] of dword;
    ScopeProbe:TScope;

function Trans485(byterw:char):byte;
begin
  result:=$FF;
  if byterw='$' then begin State:=0; exit; end else
  if byterw=#13 then begin byterw:=#0; end;
  if State>LengthResiveBuf then exit;
  Arh[State]:=byterw;
  Inc(State);
  if byterw<>#0 then exit;
  with ScopeProbe do begin Count:=Count+1; end;
  result:=State;
end;

procedure Feed(var Input:string);
var I:integer;
begin
  I:=0;
  Last:=Trans485(Input[I]);
end;

procedure Run;
var Tmp:string[4];
    I:word;
begin
  State:=5;
  Values[0]:=Trans485('$'); Values[1]:=State;
  DispSt[1]:='Z'; I:=1;
  Values[2]:=Trans485(DispSt[I]); Values[3]:=Arh[0]; Values[4]:=State;
  Values[5]:=Trans485(#13); Values[6]:=Arh[1]; Values[7]:=ScopeProbe.Count;
  Tmp[0]:=#13;
  Feed(Tmp);
  Values[8]:=Last; Values[9]:=Arh[2]; Values[10]:=Tmp[0]; Values[11]:=ScopeProbe.Count;
  Values[12]:=Trans485(#255); Values[13]:=Arh[3];
  State:=255;
  Values[14]:=Trans485('X'); Values[15]:=Arh[255]; Values[16]:=State;
  Values[17]:=Trans485(#0); Values[18]:=Arh[0]; Values[19]:=ScopeProbe.Count; Values[20]:=State;
end;

function ReadValue(Index:word):dword;
begin result:=Values[Index]; end;
end.
''')
    write_fixture(entry, f'''program ShuttleCharScopeProbe;
uses ProbeReceiver;
var Results:array[0..{len(EXPECTED)}] of DWord;
    K:word;
begin
  Run;
  for K:=0 to {len(EXPECTED)-1} do Results[K]:=ReadValue(K);
  Results[{len(EXPECTED)}]:=${MARKER:08X};
  while true do;
end.
''')
    return entry, [receiver, wire]


def run_native(entry, units):
    with patch.object(native, 'WORK', WORK / 'native'):
        compiler = native.prepare_native(TARGET)
        out, result = native.build_native(compiler, TARGET, entry, units)
    values = native_values(out, result, TARGET, compiler, entry.stem, len(EXPECTED), MARKER)
    assert values == EXPECTED, values
    return {'values': values, 'binSha256': result['sha256']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-only', action='store_true')
    args = parser.parse_args()
    snapshot = verify_snapshot(PROJECT)
    entry, units = fixture()
    hashes = {path.name: sha(path) for path in (SOURCE, entry, *units)}
    report = {'target': TARGET.name, 'hardwareTested': False,
              'archiveCaseCount': len(archive_cases()), 'sourcesSha256': hashes,
              'profiles': {'mPARM': run_native(entry, units)}}
    if not args.native_only:
        for profile in ('debug', 'release'):
            out = WORK / profile
            result = apc.build(entry, units, out, profile, target=TARGET.name)
            values, _ = execute_target(out, entry.stem, len(EXPECTED), MARKER, TARGET)
            assert values == EXPECTED, (profile, values)
            report['profiles'][profile] = {'values': values, 'binSha256': result['sha256']}
    assert snapshot == verify_snapshot(PROJECT) and sha(LISTING) == LISTING_SHA
    assert hashes == {path.name: sha(path) for path in (SOURCE, entry, *units)}
    (WORK / ('native.json' if args.native_only else 'results.json')).write_text(
        json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(f'{len(EXPECTED)} matching values per profile: ' + ', '.join(report['profiles']))


if __name__ == '__main__':
    main()
