"""Execute the checked WITH field copies in Cortex-M binaries, without hardware."""
import hashlib
import json
from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tmp/testdeps')]
from run_record_layout import observe
from compat.targets import get_target
import apc

WORK = ROOT/'build/with-copy'
SAMPLES = [
    (0, 0, 0), (255, 65535, 0xffffffff), (127, 32767, 0x7fffffff),
    (128, 32768, 0x80000000), (1, 257, 0x00010001), (0xfe, 0xff00, 0xff0000ff),
    (0xa5, 0x1234, 0x89abcdef), (0x80, 0xfedc, 0x01234567),
]
MARKER = 0x600D0C02
COLUMNS = ('GuardA', 'OrigByte', 'CopyByte', 'GuardB', 'OrigWord', 'CopyWord',
           'ExtendedByte', 'GuardC', 'OrigDWord', 'CopyDWord', 'WideByte', 'WideWord',
           'Chained', 'GuardD')


def source_bytes():
    size = len(SAMPLES)*len(COLUMNS)
    source = f"""program WithCopy;
type
  TItem=record
    GuardA,OrigByte,CopyByte,GuardB:Byte;
    OrigWord,CopyWord,ExtendedByte,GuardC:Word;
    OrigDWord,CopyDWord,WideByte,WideWord,Chained,GuardD:DWord;
  end;
  TText=record Head:string[4]; end;
var
  Results:array[0..{size+1}] of DWord;
  Item:TItem;
  LabelRec:TText;

procedure MirrorFields;
begin
  with Item do begin
    CopyByte:=OrigByte;
    CopyWord:=OrigWord;
    CopyDWord:=OrigDWord;
    ExtendedByte:=CopyByte;
    WideByte:=OrigByte;
    WideWord:=OrigWord;
    Chained:=ExtendedByte
  end;
end;

procedure CheckOne(SmallIn:Byte; HalfIn:Word; FullIn:DWord; Offset:Word);
begin
  Item.GuardA:=$A7;
  Item.GuardB:=$5D;
  Item.GuardC:=$BEEF;
  Item.GuardD:=$CAFE3210;
  Item.OrigByte:=SmallIn;
  Item.OrigWord:=HalfIn;
  Item.OrigDWord:=FullIn;
  Item.CopyByte:=$53;
  Item.CopyWord:=$4321;
  Item.CopyDWord:=$55443322;
  Item.ExtendedByte:=$FFAA;
  Item.WideByte:=$EEFF0099;
  Item.WideWord:=$AACCDD33;
  Item.Chained:=$AA77FF22;
  MirrorFields;
"""
    for i, field in enumerate(COLUMNS):
        source += f'  Results[Offset+{i}]:=Item.{field};\n'
    source += "end;\nbegin\n  LabelRec.Head:='OK';\n"
    for row, (small, half, full) in enumerate(SAMPLES):
        source += f'  CheckOne({small},{half},${full:08X},{row*len(COLUMNS)});\n'
    source += f"""  Results[{size}]:=Length(LabelRec.Head);
  Results[{size+1}]:=$600D0C02;
  while True do;
end.
"""
    return source.replace('\n','\r\n').encode('ascii')


def reference(small, half, full):
    return [0xa7, small, small, 0x5d, half, half, small, 0xbeef,
            full, full, small, half, small, 0xcafe3210]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    WORK.mkdir(parents=True, exist_ok=True)
    source = WORK/'WithCopy.mpas'
    source.write_bytes(source_bytes())
    expected = [n for pair in SAMPLES for n in reference(*pair)] + [2]
    raw = struct.pack('<4B4H6I', *reference(*SAMPLES[-1]))
    files = [source, Path(__file__).resolve(), ROOT/'compat/records.py', ROOT/'compat/with_scopes.py',
             ROOT/'tests/test_with_copy.py', ROOT/'compat/record_constants.py',
             ROOT/'fpc-arm/source/compiler/ppcrossarm.exe', ROOT/'tests/run_record_layout.py']
    rows = []
    for name in ('STM32G030F6', 'STM32F103RB', 'STM32F401CC', 'STM32F767ZI', 'STM32H743VI'):
        target = get_target(name)
        for profile in ('debug', 'release'):
            out = WORK/name/profile
            info = apc.build(source, [], out, profile, target=name)
            assert digest(out/'WithCopy.bin') == info['sha256']
            values, stats = observe(out, source.stem, len(expected), MARKER, target,
                                    expected_bytes={'Item':raw}, watch_symbols=('_$$_MIRRORFIELDS',))
            assert values == expected, (name, profile, values)
            calls = stats['watchedCalls']
            assert list(calls.values()) == [len(SAMPLES)], calls
            assert not stats['unalignedRamAccesses']
            listing = (out/'WithCopy.disasm.txt').read_text()
            # ARMv6-M may encode an internal jump as BL <MirrorFields+offset>.
            symbol, = calls
            sites = re.findall(r'^\s*([0-9a-f]+):.*\bbl\s+\w+ <'+re.escape(symbol)+'>', listing, re.M)
            assert len(sites) == 1, sites
            body = listing.split('<'+symbol+'>:', 1)[1].split('\n\n', 1)[0]
            # Exclude literal loads that fetch the address of Item via PC.
            widths = re.findall(r'\b(ldr[bh]?|str[bh]?)\s+\w+,\s*\[(?!pc\b)', body)
            expected_ops = 'ldrb strb ldrh strh ldr str ldrb strh ldrb str ldrh str ldrh str'
            assert widths == expected_ops.split(), (name, profile, widths)
            row = dict(widths=widths, target=name, profile=profile, sha256=info['sha256'], flash=info['flashBytes'],
                       staticRam=info['staticRamBytes'], stack=stats['observedStackBytes'],
                       checks=len(values), calls=calls, sites=sites, instructions=stats['executedInstructions'])
            rows.append(row)
            print(name, profile, row['checks'], row['stack'], flush=True)
    report = dict(inputs={p.relative_to(ROOT).as_posix():digest(p) for p in files}, samples=SAMPLES,
                  columns=COLUMNS, expected=expected, finalRecordHex=raw.hex(), hardwareTested=False, rows=rows)
    (WORK/'verified.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
