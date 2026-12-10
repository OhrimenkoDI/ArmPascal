"""Check Char literals assigned to and read from a directly imported variable."""
import json

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/imported-char-literals'
NAME = 'ImportedCharLiteralProbe'
MARKER = 0x600D00BB
EXPECTED = [78, 69, 83, 87, 255, 0, 1, 180, 90]
SOURCE = f"""program {NAME};
uses CharMarkers, MarkerWriter;
var Results:array[0..9] of DWord;

procedure LocalShadow;
var Side:Char;
begin
  Side:='Z';
  Results[8]:=Byte(Side);
end;

begin
  SetMarkers(0);
  Results[0]:=Byte(Side); Results[1]:=Byte(Column);
  SetMarkers(1);
  Results[2]:=Byte(Side); Results[3]:=Byte(Column);
  Side:=#255;
  Column:=#0;
  Results[4]:=Byte(Side); Results[5]:=Byte(Column);
  if Side=#255 then Results[6]:=1;
  Results[7]:=Other;
  LocalShadow;
  Results[9]:={MARKER};
  while true do;
end.
"""
MARKERS = """unit CharMarkers;
var Side,Column:Char; Other:Byte;
implementation
end.
"""
WRITER = """unit MarkerWriter;
uses CharMarkers;
procedure SetMarkers(Polar:Byte);
implementation
procedure SetMarkers(Polar:Byte);
begin
  if Polar=0 then Side:='N' else Side:='S';
  if Polar=0 then Column:='E' else Column:='W';
  Other:=180;
end;
end.
"""


def write(source, data):
    source.write_bytes(data.replace('\n','\r\n').encode('ascii'))
    return source


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    source = write(WORK / (NAME + '.mpas'), SOURCE)
    units = [write(WORK / 'CharMarkers.mpas', MARKERS), write(WORK / 'MarkerWriter.mpas', WRITER)]
    native.WORK = WORK / 'native'
    native_target = get_target('STM32H743VI')
    compiler = native.prepare_native(native_target)
    native_out, legacy = native.build_native(
        compiler, native_target, source, units, options=('-SSA', '-O11111114'),
    )
    native_result = native_values(native_out, legacy, native_target, compiler, NAME, len(EXPECTED), MARKER)
    assert native_result == EXPECTED, (native_result, EXPECTED)
    print(native_target.name, len(native_result), 'mPARM results matched', flush=True)
    images = []
    for name in ('STM32H743VI', 'STM32H723ZG', 'STM32F401RC'):
        target = get_target(name)
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            built = apc.build(source, units, out, profile, target=name)
            values, _ = execute_target(out, NAME, len(EXPECTED), MARKER, target)
            assert values == native_result, (name, profile, values)
            images.append({'target': name, 'profile': profile, 'sha256': built['sha256']})
            print(name, profile, len(values), 'imported Char checks passed', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': EXPECTED, 'nativeSha256': legacy['sha256'], 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
