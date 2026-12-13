"""Compare four mPARM Integer(Sin(...)) expressions against Python math in a Cortex-M7 model."""
import json
import math
from pathlib import Path
import struct
import tempfile

import compare_targets as native
from compat.targets import get_target
from emulator_version import engine_info
from run_record_strings import native_values

NAME = 'TrigNative'
TARGET = get_target('STM32H743VI')
MARKER = 0x60131551
POINTS = range(-384, 385)
COUNT = len(POINTS)*5
SOURCE = f"""program {NAME};
var Results: array[0..{COUNT}] of DWord;
    Angle: Real;
    SampleIndex, WriteIndex: Word;
procedure SaveValue(Value: Integer);
begin
  Results[WriteIndex]:=Word(Value);
  WriteIndex:=WriteIndex+1;
end;
begin
  WriteIndex:=0;
  Angle:=-3.0;
  for SampleIndex:=0 to 768 do
  begin
    memcpy(@Results[WriteIndex], @Angle, 4);
    WriteIndex:=WriteIndex+1;
    SaveValue(Integer(10000.0*Sin(Angle)));
    SaveValue(Integer(5000.0*Sin(Angle+1.57)));
    SaveValue(Integer(9000.0*Sin(4.0*Angle)));
    SaveValue(Integer(5000.0*Sin(Angle)+2000.0*Sin(3.0*Angle)));
    Angle:=Angle+0.0078125;
  end;
  Results[{COUNT}]:={MARKER};
  while true do;
end.
"""


def f32(x):
    return struct.unpack('<f', struct.pack('<f', x))[0]


def reference(x, conv):
    def sine(t):
        return conv(math.sin(conv(t)))
    return [conv(10000*sine(x)), conv(5000*sine(x+conv(1.57))),
            conv(9000*sine(4*x)), conv(conv(5000*sine(x))+conv(2000*sine(3*x)))]


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    engine = engine_info()
    base = native.ROOT/'build/trig-1551'
    base.mkdir(exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix='probe-', dir=base))
    print(root, flush=True)
    source = root/(NAME+'.mpas')
    source.write_bytes(SOURCE.replace('\n', '\r\n').encode('ascii'))
    native.WORK = root/'native'
    compiler = native.prepare_native(TARGET)
    out, built = native.build_native(compiler, TARGET, source, [], options=('-SSA', '-O11111114'),
                                     libraries=('__Lib_String.emcl', '__Lib_Trigon.emcl'))
    words = native_values(out, built, TARGET, compiler, NAME, COUNT, MARKER, instruction_limit=25_000_000)
    rows, differences = [], []
    for row, i in enumerate(POINTS):
        x = i/128
        angle, *raw = words[row*5:row*5+5]
        assert angle == struct.unpack('<I', struct.pack('<f', x))[0], (i, angle)
        assert all(0 <= v < 65536 for v in raw)
        actual = [v if v < 32768 else v-65536 for v in raw]
        fp64, fp32 = reference(x, float), reference(x, f32)
        ref64, ref32 = [list(map(math.trunc, values)) for values in (fp64, fp32)]
        rows.append(dict(i=i, angle=x, actual=actual, ref64=ref64, ref32=ref32))
        for j, v in enumerate(actual):
            if v != ref64[j] or v != ref32[j]:
                differences.append(dict(i=i, angle=x, expression=j+1, actual=v, fp64=fp64[j],
                                        fp32=fp32[j], ref64=ref64[j], ref32=ref32[j]))
    report = dict(target=TARGET.name, model='Cortex-M7', engine=engine, hardwareTested=False,
                  sha256=built['sha256'], inputs=built['inputHashes'], source=native.sizes.sha(source),
                  flashBytes=built['flashBinBytes'], ramBytes=built['staticRamBytes'],
                  differences=differences, rows=rows)
    for key in ('ref64', 'ref32'):
        errors = [abs(a-b) for r in rows for a, b in zip(r['actual'], r[key])]
        report[key] = dict(total=len(errors), mismatches=sum(bool(e) for e in errors),
                           maximum=max(errors), byExpression=[sum(bool(e) for e in errors[j::4])
                                                              for j in range(4)])
        print(key, report[key])
    print(differences[:6])
    (root/'verified.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    # Pin this native compiler and grid at integer precision. The f32 reference
    # rounds math.sin and each operation to nearest, unlike the legacy runtime.
    assert report['ref64']['mismatches'] == 0, differences[:10]
    assert report['ref32']['maximum'] == 1
    assert [(d['i'], d['expression']) for d in differences] == [
        (-331, 1), (-240, 3), (240, 3), (331, 1)]


if __name__ == '__main__':
    main()
