"""Check direct Char results stored into bounded legacy strings."""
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

NAME = 'CharStore'
MARKER = 0x60131543
PROGRAM = """program CharStore;
var Results: array[0..769] of DWord;
    Calls: DWord;
    I:Word;
function Digit(V:Byte):Char;
begin
  Inc(Calls);
  V:=V and 15;
  if V<10 then Result:=Char(Byte('0')+V)
  else Result:=Char(Byte('A')+V-10);
end;
procedure Render(V:Byte; Offset:Word);
var Txt:string[2];
begin
  Txt:='00';
  Txt[0]:=Digit(V shr 4);
  Txt[1]:=Digit(V);
  Results[Offset]:=Txt[0];
  Results[Offset+1]:=Txt[1];
  Results[Offset+2]:=Txt[2];
end;
begin
  for I:=0 to 255 do Render(Byte(I), I*3);
  Results[768]:=Calls;
  Results[769]:=$60131543;
  while true do;
end.
"""


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mparm-copy', action='store_true')
    args = parser.parse_args()
    root = Path(tempfile.mkdtemp(prefix='charstore-', dir=ROOT/'build'))
    print(root, flush=True)
    source = root/(NAME+'.mpas')
    source.write_bytes(PROGRAM.replace('\n','\r\n').encode('ascii'))
    oracle = [x for i in range(256) for x in (*f'{i:02X}'.encode('ascii'), 0)]+[512]
    report = dict(hardwareTested=False, count=len(oracle))
    target = get_target('STM32H743VI')
    if args.mparm_copy:
        import compare_targets as native
        from run_record_strings import native_values
        native.WORK = root/'native'
        compiler = native.prepare_native(target)
        out, image = native.build_native(compiler, target, source, [], options=('-SSA','-O11111114'))
        values = native_values(out, image, target, compiler, NAME, len(oracle), MARKER)
        assert values == oracle, [(i,a,b) for i,(a,b) in enumerate(zip(values,oracle)) if a!=b][:10]
        report['legacy'] = image['sha256']
        print('mPARM', len(values), flush=True)
    for chip in ('STM32H743VI', 'STM32F401RC'):
        for mode in ('debug', 'release'):
            out = root/chip/mode
            image = apc.build(source, [], out, mode, target=chip)
            values, stats = execute_target(out, NAME, len(oracle), MARKER, get_target(chip))
            assert values == oracle and not stats['mmio']
            report[chip+'-'+mode] = image['sha256']
    (root/'verified.json').write_text(json.dumps(report, indent=2)+'\n')


if __name__ == '__main__':
    main()
