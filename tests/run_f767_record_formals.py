"""Verify shadow-free reuse of a record VAR formal name in other routines."""
import json

import apc
import compare_targets as native
from compat.targets import TARGETS
from run_record_layout import observe
from run_record_strings import native_values


ROOT = native.ROOT
WORK = ROOT / 'build/f767-record-formals'
MARKER = 0x600D0075
EXPECTED = [2, 361, 0, 65, 66, 0, 0xCAFE]
OWNER = """unit ConfigUnit;
type TDeviceConfig=record HostName:string[8]; ControlWord,GuardWord:word; end;
     PDeviceConfig=^TDeviceConfig;
procedure SetHostName(var Config:TDeviceConfig);
procedure ClearControl(Config:PDeviceConfig);
function ReadControl(Config:PDeviceConfig):word;
implementation
procedure SetHostName(var Config:TDeviceConfig);
begin Config.HostName:='AB'; end;
procedure ClearControl(Config:PDeviceConfig);
begin Config^.ControlWord:=0; end;
function ReadControl(Config:PDeviceConfig):word;
begin result:=Config^.ControlWord; end;
end.
"""
PROBE = """program RecordFormalProbe;
uses ConfigUnit;
var StateBlock:TDeviceConfig; Results:array[0..7] of dword;
begin
  StateBlock.ControlWord:=361; StateBlock.GuardWord:=$CAFE;
  SetHostName(StateBlock);
  Results[0]:=Length(StateBlock.HostName); Results[1]:=ReadControl(@StateBlock);
  ClearControl(@StateBlock); Results[2]:=StateBlock.ControlWord;
  Results[3]:=Byte(StateBlock.HostName[0]); Results[4]:=Byte(StateBlock.HostName[1]);
  Results[5]:=Byte(StateBlock.HostName[2]); Results[6]:=StateBlock.GuardWord;
  Results[7]:=$600D0075;
  while true do;
end.
"""


def main():
    inputs = WORK / 'inputs'
    inputs.mkdir(parents=True, exist_ok=True)
    source, unit = inputs / 'RecordFormalProbe.mpas', inputs / 'ConfigUnit.mpas'
    for path, text in ((source, PROBE), (unit, OWNER)):
        path.write_bytes(text.replace('\n', '\r\n').encode('ascii'))
    target = TARGETS['STM32F767ZI']
    native.WORK = WORK / 'native'
    compiler = native.prepare_native(target)
    out, built = native.build_native(compiler, target, source, [unit], libraries=['__Lib_String.emcl'])
    values = native_values(out, built, target, compiler, source.stem, len(EXPECTED), MARKER)
    assert values == EXPECTED, ('mPARM', values, EXPECTED)
    result = {'target': target.name, 'hardwareTested': False,
              'mPARM': {'values': values, 'binSha256': built['sha256']}, 'profiles': {}}
    for profile in ('debug', 'release'):
        out = WORK / profile
        built = apc.build(source, [unit], out, profile, target=target.name)
        values, stats = observe(out, source.stem, len(EXPECTED), MARKER, target)
        assert values == EXPECTED, (profile, values, EXPECTED)
        result['profiles'][profile] = {'values': values, 'execution': stats,
                                       'binSha256': built['sha256']}
    (ROOT / 'reports/f767-record-formals-tests.json').write_text(
        json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(target.name, len(EXPECTED), 'values match mPARM and ARM Debug/Release')


if __name__ == '__main__':
    main()
