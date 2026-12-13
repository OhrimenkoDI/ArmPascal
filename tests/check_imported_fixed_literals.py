"""Compare literals passed to an imported Boolean function with writable string parameters."""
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
from compat.frontend import CompatibilityError

NAME = 'ImportedLiteral'
MARKER = 0x600DB113
EXPECTED = [6, 4, 3, 3, 90, 49, 6, 0, 8, 7, 90, 49]
signature='function Observe(Key: Word; var Caption: TBig; var Units: TSmall; var LowText, HighText: TSmall): Boolean;'
contents={'Measure':f"""unit Measure;
type TBig=string[12]; TSmall=string[8];
var Saved: array[0..11] of DWord;
{signature}
implementation
{signature}
var N: Byte;
begin
  N:=Length(Caption); Saved[Key]:=N;
  N:=Length(Units); Saved[Key+1]:=N;
  N:=Length(LowText); Saved[Key+2]:=N;
  N:=Length(HighText); Saved[Key+3]:=N;
  LowText[0]:='Z';
  Saved[Key+4]:=Byte(LowText[0]);
  Saved[Key+5]:=Byte(HighText[0]);
  Result:=True;
end;
end.
""",'Client':"""unit Client;
uses Measure;
procedure RunProbe;
implementation
procedure RunProbe;
var Posn:Word;
begin
  Posn:=5;
  Observe(0,'Bounds','unit','123','123');
  Observe(Posn+1,'Bounds','','12345678','1000000');
end;
end.
""",NAME:"""program ImportedLiteral;
uses Client, Measure;
var Results:array[0..12] of DWord;
    I:Word;
begin
  RunProbe;
  for I:=0 to 11 do Results[I]:=Saved[I];
  Results[12]:=$600DB113;
  while true do;
end.
"""}


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--expect-mp001', action='store_true', help='Reproduce the 2a34884 failure')
    parser.add_argument('--mparm-copy', action='store_true')
    args = parser.parse_args()
    work = Path(tempfile.mkdtemp(prefix='imported-fixed-', dir=ROOT/'build'))
    print(work, flush=True)
    for key, body in contents.items():
        (work/(key+'.mpas')).write_bytes(body.replace('\n','\r\n').encode('ascii'))
    source = work/(NAME+'.mpas')
    units = [work/'Measure.mpas', work/'Client.mpas']
    target = get_target('STM32H743VI')
    report = dict(expected=EXPECTED, hardwareTested=False, expectMP001=args.expect_mp001)
    if args.mparm_copy:
        import compare_targets as native
        from run_record_strings import native_values
        native.WORK = work/'native'
        compiler = native.prepare_native(target)
        out, image = native.build_native(compiler, target, source, units, options=('-SSA','-O11111114'),
                                         libraries=('__Lib_String.emcl',))
        observed = native_values(out, image, target, compiler, NAME, len(EXPECTED), MARKER)
        assert observed == EXPECTED, observed
        report['legacy'] = dict(values=observed, sha256=image['sha256'])
    for mode in ('debug', 'release'):
        out = work/mode
        try:
            image = apc.build(source, units, out, mode, target=target.name)
        except (CompatibilityError, ValueError, RuntimeError) as exc:
            if not args.expect_mp001 or 'Client.mpas(9,13) Error: MP001:' not in str(exc):
                raise
            assert not (out/'build-result.json').exists()
            report[mode] = 'Client.mpas(9,13) MP001'
        else:
            assert not args.expect_mp001
            observed, _ = execute_target(out, NAME, len(EXPECTED), MARKER, target)
            assert observed == EXPECTED, observed
            report[mode] = dict(values=observed, sha256=image['sha256'])
    print(report)
    (work/'verified.json').write_text(json.dumps(report, indent=2)+'\n')


if __name__ == '__main__':
    main()
