"""Execute the bounded WITH/IF grammar in Cortex-M binaries, without hardware."""
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tmp/testdeps')]
from run_record_layout import observe
from compat.targets import get_target
import apc

WORK = ROOT/'build/with-if'
SAMPLES = [(0, 0), (1, 65535), (126, 32767), (127, 32768),
           (128, 32769), (129, 32768), (254, 1), (255, 65534)]
MARKER = 0x600D1F02
COLUMNS = ('EqualFlag', 'DifferentFlag', 'BelowFlag', 'AboveFlag', 'LowFlag', 'HighFlag',
           'Latch', 'Tag', 'Level')


def source_bytes():
    size = len(SAMPLES)*len(COLUMNS)
    source = f"""program WithIf;
type
  TItem=record
    Tag:Byte;
    Level:Word;
    EqualFlag,DifferentFlag,BelowFlag,AboveFlag,LowFlag,HighFlag:Byte;
    Latch:Word;
  end;
  TText=record Head:string[4]; end;
var
  Results:array[0..{size+1}] of DWord;
  Item:TItem;
  LabelRec:TText;

procedure Choose(Sample:Byte; Reading,Offset:Word);
begin
  Item.Tag:=Sample;
  Item.Level:=Reading;
  with Item do begin
    Latch:=17;
    if Tag=127 then EqualFlag:=1 else EqualFlag:=2;
    if (Tag<>$7F) then begin DifferentFlag:=255; end else DifferentFlag:=0;
    if Tag<128 then BelowFlag:=5 else begin BelowFlag:=6 end;
    if Tag>128 then AboveFlag:=7 else AboveFlag:=8;
    if Level<=32768 then LowFlag:=9 else LowFlag:=10;
    if (Level>=$8000) then HighFlag:=11 else HighFlag:=12;
    if Level=$FFFF then begin Latch:=$FFFF; end
  end;
"""
    for i, field in enumerate(COLUMNS):
        source += f'  Results[Offset+{i}]:=Item.{field};\n'
    source += "end;\nbegin\n  LabelRec.Head:='OK';\n"
    for row, (tag, level) in enumerate(SAMPLES):
        source += f'  Choose({tag},{level},{row*len(COLUMNS)});\n'
    source += f"""  Results[{size}]:=Length(LabelRec.Head);
  Results[{size+1}]:=$600D1F02;
  while True do;
end.
"""
    return source.replace('\n','\r\n').encode('ascii')


def reference(tag, level):
    return [1 if tag == 127 else 2, 255 if tag != 127 else 0,
            5 if tag < 128 else 6, 7 if tag > 128 else 8,
            9 if level <= 32768 else 10, 11 if level >= 32768 else 12,
            65535 if level == 65535 else 17, tag, level]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    WORK.mkdir(parents=True, exist_ok=True)
    source = WORK/'WithIf.mpas'
    source.write_bytes(source_bytes())
    expected = [n for pair in SAMPLES for n in reference(*pair)] + [2]
    files = [source, Path(__file__).resolve(), ROOT/'compat/records.py', ROOT/'compat/with_scopes.py',
             ROOT/'fpc-arm/source/compiler/ppcrossarm.exe', ROOT/'tests/run_record_layout.py']
    rows = []
    for name in ('STM32G030F6', 'STM32F103RB', 'STM32F401CC', 'STM32F767ZI', 'STM32H743VI'):
        target = get_target(name)
        for profile in ('debug', 'release'):
            out = WORK/name/profile
            info = apc.build(source, [], out, profile, target=name)
            assert digest(out/'WithIf.bin') == info['sha256']
            values, stats = observe(out, source.stem, len(expected), MARKER, target,
                                    watch_symbols=('_$$_CHOOSE$',))
            assert values == expected, (name, profile, values)
            calls = stats['watchedCalls']
            assert list(calls.values()) == [len(SAMPLES)], calls
            assert not stats['unalignedRamAccesses']
            listing = (out/'WithIf.disasm.txt').read_text()
            # ARMv6-M may encode an internal jump as BL <Choose+offset>.
            symbol, = calls
            sites = re.findall(r'^\s*([0-9a-f]+):.*\bbl\s+\w+ <'+re.escape(symbol)+'>', listing, re.M)
            assert len(sites) == len(SAMPLES), sites
            row = dict(target=name, profile=profile, sha256=info['sha256'], flash=info['flashBytes'],
                       staticRam=info['staticRamBytes'], stack=stats['observedStackBytes'],
                       checks=len(values), calls=calls, sites=sites, instructions=stats['executedInstructions'])
            rows.append(row)
            print(name, profile, row['checks'], row['stack'], flush=True)
    report = dict(inputs={p.relative_to(ROOT).as_posix():digest(p) for p in files}, samples=SAMPLES,
                  columns=COLUMNS, expected=expected, hardwareTested=False, rows=rows)
    (WORK/'verified.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
