"""Verify the shared ARM bit operations library in H743 code."""
import apc
from arm_emulator import execute_target
from compat.targets import get_target


WORK = apc.ROOT / 'build/h743-bit-ops'
NAME = 'H743BitOpsProbe'
TARGET = get_target('STM32H743VI')
MARKER = 0x600D0020
SOURCE = f'''program {NAME};
var Results: array[0..82] of DWord;
    Mask, Index: DWord;
begin
  for Index := 0 to 40 do begin
    Mask := 0;
    SetBit(Mask, Index);
    Results[Index] := Mask;
    if TestBit(Mask, Index) then Results[41+Index] := 1;
    ClearBit(Mask, Index);
    Results[41+Index] := Results[41+Index] or Mask;
  end;
  Results[82] := {MARKER};
  while true do;
end.
'''


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    file = WORK / (NAME + '.mpas')
    file.write_bytes(SOURCE.replace('\n', '\r\n').encode('ascii'))
    expected = [1 << index if index < 32 else 0 for index in range(41)]
    expected += [int(index < 32) for index in range(41)]
    for profile in ('debug', 'release'):
        out = WORK / profile
        apc.build(file, [], out, profile, target=TARGET.name, libraries=('bit-ops-h743',))
        result, _ = execute_target(out, NAME, len(expected), MARKER, TARGET)
        assert result == expected, (profile, result)
        print(profile, 'H743 SetBit, ClearBit and TestBit verified on 41 indices')


if __name__ == '__main__':
    main()
