"""Check literal Byte stores, comparisons, and local lookup tables."""

import json

import apc
import compare_targets as legacy
from arm_emulator import execute_target
from compat.targets import get_target
from run_f767_goz_window_legacy_math import write
from run_record_strings import native_values


WORK = apc.ROOT / 'build/byte-array-var-literals'
NAME = 'ByteArrayVarProbe'
MARKER = 0x600D00A6
EXPECTED = [0xA5, 0x20, 0xA5, 0, 0xA5, 0xE0, 0xA5, 0x37, 0x20, 0x30, 0xEF, 0x54, 0x20, 0, 0xE0,
            0x4C54, 0x3231, 0xAFEF, 0xE000, 0xA5]
EXPECTED += [
    int(chr(value) in '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_.')
    + (2 if 128 <= value < 224 else 0)
    for value in range(256)
]
ARRAY_TYPE = '''unit ByteArrayLayout;
type TProbeBlock = array[0..7] of Byte;
implementation
end.
'''
SOURCE = '''program ByteArrayVarProbe;
uses ByteArrayLayout;
var SectorData: TProbeBlock;
    Results: array[0..276] of DWord;
    DigitText: string[8];
    ProbeIndex: Word;
procedure PutBytes(var Destination: TProbeBlock; Offset: Word; AbsoluteIndex, BaseIndex: DWord);
var Digits: array[0..2] of Byte;
    Position: Short;
begin
  Position := 1;
  Digits[0] := 7;
  Destination[6+Position] := '0' + Digits[Position-1];
  Destination[Offset] := ' ';
  Destination[3] := #0;
  Destination[Word(AbsoluteIndex-BaseIndex)] := #224;
end;
function DigitCode(Operand: Word): Byte;
begin
  DigitText[0] := '0' + Byte(Operand div 2);
  Result := Byte(DigitText[0]);
end;
function Lookup(Position: Word): Byte;
const Codes: array[2..5] of Byte = ('T',' ',#0,#224);
begin
  Result := Codes[Position];
end;
function StoreCase(var Destination: TProbeBlock; Offset, Operand: Word): DWord;
var SelectedByte: Byte;
begin
  case Offset of
    0: SelectedByte := 'T';
    1,2: SelectedByte := '0' + Byte((Operand div 2) mod 256)
    else SelectedByte := #0;
  end;
  case Offset of
    0: Destination[Offset] := 'L';
    1,2: Destination[Offset] := '0' + Byte(Operand mod 256)
    else Destination[Offset] := #224;
  end;
  Result := DWord(Destination[Offset])*256+SelectedByte;
end;
function ClassifyByte(Element: Byte): Byte;
begin
  Result := 0;
  if ((Element >= '0') and (Element <= '9')) or ((Element >= 'A') and (Element <= 'Z'))
     or ((Element >= 'a') and (Element <= 'z')) or (Element = '_') or (Element = '.') then
    Result := 1;
  if (Element >= #128) and (Element < #224) then Result := Result + 2;
end;
begin
  for ProbeIndex := 0 to 7 do SectorData[ProbeIndex] := $A5;
  PutBytes(SectorData,1,$80010005,$80000000);
  for ProbeIndex := 0 to 7 do Results[ProbeIndex] := SectorData[ProbeIndex];
  Results[8] := DigitCode(480);
  Results[9] := DigitCode(0);
  Results[10] := DigitCode(382);
  for ProbeIndex := 2 to 5 do Results[9+ProbeIndex] := Lookup(ProbeIndex);
  Results[15] := StoreCase(SectorData,0,0);
  Results[16] := StoreCase(SectorData,1,514);
  Results[17] := StoreCase(SectorData,2,895);
  Results[18] := StoreCase(SectorData,3,0);
  Results[19] := SectorData[4];
  for ProbeIndex := 0 to 255 do Results[20+ProbeIndex] := ClassifyByte(Byte(ProbeIndex));
  Results[276] := $600D00A6;
  while true do;
end.
'''


def main():
    source = write(WORK / (NAME + '.mpas'), SOURCE)
    unit = write(WORK / 'ByteArrayLayout.mpas', ARRAY_TYPE)
    native_target = get_target('STM32H743VI')
    legacy.WORK = WORK / 'native'
    compiler = legacy.prepare_native(native_target)
    native_out, native = legacy.build_native(compiler, native_target, source, [unit], options=('-SSA', '-O11111114'))
    native_results = native_values(native_out, native, native_target, compiler, NAME, len(EXPECTED), MARKER)
    assert native_results == EXPECTED, native_results
    images = []
    for name in ('STM32H743VI', 'STM32H723ZG', 'STM32F401RC'):
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            built = apc.build(source, [unit], out, profile, target=name)
            values, _ = execute_target(out, NAME, len(EXPECTED), MARKER, get_target(name))
            assert values == EXPECTED, (name, profile, values)
            images.append({'target': name, 'profile': profile, 'sha256': built['sha256']})
            print(name, profile, len(values), 'Byte results matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': EXPECTED, 'nativeSha256': native['sha256'], 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
