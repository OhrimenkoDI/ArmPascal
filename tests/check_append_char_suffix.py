"""Legacy string self-appends with an intervening Char and a literal suffix."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tmp/testdeps')]
import apc
from arm_emulator import execute_target
from compat.targets import get_target

SOURCE = """program AppendCharTest;
var Calls: DWord;
    Results: array[0..43] of DWord;
function Digit(N:Byte):Char;
begin
  Inc(Calls);
  if N=0 then Result:=#0 else Result:='F';
end;
procedure Render(Index:Byte; Offset:Word);
var Txt:string[8];
    I:Word;
begin
  Txt:='P';
  if Index>=3 then Txt:=Txt+'-'+Char(48+Index)+#13+#10
  else if Index=1 then Txt:=Txt+Digit(Index)+' '
  else Txt:=Txt+'-'+Digit(Index)+#13+#10;
  for I:=0 to 5 do Results[Offset+I]:=0;
  I:=0;
  while (I<5) and (Txt[I]<>#0) do begin
    Results[Offset+I]:=Txt[I];
    Inc(I);
  end;
  Results[Offset+6]:=I;
end;
begin
  Render(1,0);
  Render(2,7);
  Render(0,14);
  Render(3,21);
  Render(208,28);
  Render(255,35);
  Results[42]:=Calls;
  Results[43]:=$600DB113;
  while true do;
end.
"""
NAME = 'AppendCharTest'
MARKER = 0x600DB113


def expected():
    values = []
    for arg in (1, 2, 0, 3, 208, 255):
        code = (48+arg) % 256 if arg >= 3 else 70 if arg else 0
        data = b'PF ' if arg == 1 else b'P-'+bytes([code])+b'\r\n'
        data = data.split(b'\0')[0]
        values.extend([*data.ljust(6, b'\0'), len(data)])
    return values+[3]


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mparm-copy', action='store_true')
    args = parser.parse_args()
    work = Path(tempfile.mkdtemp(prefix='append-char-', dir=ROOT/'build'))
    print(work, flush=True)
    source = work/(NAME+'.mpas')
    source.write_bytes(SOURCE.replace('\n','\r\n').encode('ascii'))
    oracle = expected()
    report = dict(expected=oracle, hardwareTested=False, images={})
    if args.mparm_copy:
        import compare_targets as native
        from run_record_strings import native_values
        target = get_target('STM32H743VI')
        native.WORK = work/'native'
        compiler = native.prepare_native(target)
        out, image = native.build_native(compiler, target, source, [], options=('-SSA','-O11111114'))
        values = native_values(out, image, target, compiler, NAME, len(oracle), MARKER)
        print('mPARM', values, flush=True)
        assert values == oracle, oracle
        report['legacy'] = image['sha256']
    for chip in ('STM32H743VI','STM32F401RC'):
        target = get_target(chip)
        for profile in ('debug','release'):
            out = work/chip/profile
            image = apc.build(source, [], out, profile, target=chip)
            values, _ = execute_target(out, NAME, len(oracle), MARKER, target)
            assert values == oracle, values
            report['images'][chip+'-'+profile] = image['sha256']
    (work/'verified.json').write_text(json.dumps(report, indent=2)+'\n')


if __name__ == '__main__':
    main()
