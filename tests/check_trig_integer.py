"""Bounded signed casts of scaled trigonometric expressions on H743."""
import json
import math
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests'), str(ROOT/'tmp/testdeps')]
import apc
from arm_emulator import execute_target
import run_extended_longint as vfp
from compat.targets import get_target

NAME = 'TrigCast'
ANGLES = [i/8-3 for i in range(49)] + [-2.5859375, 2.5859375]
N = len(ANGLES)
COUNT = 4*N
SOURCE = f"""program TrigCast;
var Results: array[0..{COUNT}] of DWord;
    I:Word;
procedure Evaluate(Offset:Word; A:Real);
var S:array[0..3] of Integer;
    V:Integer;
begin
  S[0]:=Integer(10000.0*Sin(A));
  S[1]:=Integer(5000.0*Sin(A+1.57));
  V:=Integer(9000.0*Sin(4.0*A));
  S[2]:=V;
  S[3]:=Integer(5000.0*Sin(A)+2000.0*Sin(3.0*A));
  Results[Offset]:=DWord(LongInt(S[0]));
  Results[Offset+1]:=DWord(LongInt(S[1]));
  Results[Offset+2]:=DWord(LongInt(S[2]));
  Results[Offset+3]:=DWord(LongInt(S[3]));
end;
begin
  for I:=0 to 48 do Evaluate(I*4,I*0.125-3.0);
  Evaluate(196,-2.5859375);
  Evaluate(200,2.5859375);
  Results[{COUNT}]:={vfp.MARKER};
  while true do;
end.
"""


def oracle():
    expected = []
    for a in ANGLES:
        values = (10000*math.sin(a), 5000*math.sin(a+1.57), 9000*math.sin(4*a),
                  5000*math.sin(a)+2000*math.sin(3*a))
        expected.extend(math.trunc(x) & 0xffffffff for x in values)
    return expected


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    root = Path(tempfile.mkdtemp(prefix='trig-cast-', dir=ROOT/'build'))
    print(root,flush=True)
    source = root/(NAME+'.mpas')
    source.write_bytes(SOURCE.replace('\n','\r\n').encode('ascii'))
    expected = oracle()
    target = get_target('STM32H743VI')
    report = dict(hardwareTested=False, count=COUNT)
    for mode in ('debug', 'release'):
        for fpu in ('auto', 'soft'):
            out = root/(mode+'-'+fpu)
            built = apc.build(source, [], out, mode, target=target.name, fpu=fpu)
            code = (out/(NAME+'.disasm.txt')).read_text('ascii').lower()
            assert code.count('<fpc_sin_real>') >= 5
            assert ('vcvt.s32.f64' in code) == (fpu == 'auto')
            if fpu == 'auto':
                values = vfp.run_vfp(out, NAME, COUNT)
                model = 'Cortex-A15 Thumb VFP'
            else:
                values, stats = execute_target(out, NAME, COUNT, vfp.MARKER, target,
                                               instruction_limit=6000000)
                assert not stats['mmio']
                model = 'Cortex-M7 soft'
            assert expected == values, [(i,a,b) for i,(a,b) in enumerate(zip(expected,values)) if a!=b][:15]
            report[out.name] = dict(sha256=built['sha256'], model=model)
    (root/'verified.json').write_text(json.dumps(report, indent=2)+'\n')


if __name__ == '__main__':
    main()
