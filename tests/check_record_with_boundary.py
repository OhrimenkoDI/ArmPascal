"""Execute neutral record access before and after a structured WITH. No SWD."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tmp/testdeps')]
from run_record_layout import observe
from compat.targets import get_target
import apc

SOURCE = """program WithBoundary;
type
  TData = packed record
    case Byte of
      0: (B0,B17: Byte);
      1: (Whole: Word);
  end;
  TItem = record Tag: Byte; end;
var
  Results: array[0..6] of DWord;
  V: TData;
  Item: TItem;

procedure Exercise(var X: TData);
begin
  X.B0 := 165;
  with Item do begin
    Tag := 7;
  end;
  X.B17 := 90;
end;
begin
  V.B0 := 11;
  V.B17 := 13;
  Results[0] := V.Whole;
  Exercise(V);
  Results[1] := V.B0;
  Results[2] := Item.Tag;
  Results[3] := V.B17;
  Results[4] := V.Whole;
  Results[5] := SizeOf(TData);
  Results[6] := $600D0B17;
  while True do;
end.
"""
EXPECTED = [0x0d0b, 165, 7, 90, 0x5aa5, 2]


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    work = ROOT/'build/with-boundary'
    work.mkdir(parents=True, exist_ok=True)
    source = work/'WithBoundary.mpas'
    source.write_bytes(SOURCE.replace('\n','\r\n').encode('ascii'))
    rows = []
    for name in ('STM32G030F6', 'STM32F103RB', 'STM32F401CC', 'STM32F767ZI', 'STM32H743VI'):
        target = get_target(name)
        for profile in ('debug', 'release'):
            out = work/name/profile
            info = apc.build(source, [], out, profile, target=name)
            values, stats = observe(out, source.stem, len(EXPECTED), 0x600D0B17, target)
            assert values == EXPECTED, (name, profile, values)
            rows.append(dict(target=name, profile=profile, sha256=info['sha256'], values=values))
            print(name, profile, values, flush=True)
    (work/'verified.json').write_text(json.dumps(rows, indent=2)+'\n', encoding='ascii')


if __name__ == '__main__':
    main()
