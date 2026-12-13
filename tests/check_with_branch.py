"""Execute the conditional WITH copies in Cortex-M binaries, without hardware."""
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

WORK = ROOT/'build/with-branch'
INPUTS = [
    (0, 0, 0), (255, 65535, 0xffffffff), (127, 32767, 0x7fffffff),
    (128, 32768, 0x80000000), (1, 257, 0x00010001), (0xfe, 0xff00, 0xff0000ff),
    (0xa5, 0x1234, 0x89abcdef), (0x80, 0xfedc, 0x01234567),
]
SAMPLES = [(flag, *values) for values in INPUTS for flag in (0, 1)]
MARKER = 0x600D0B02
COLUMNS = ('Gate', 'GuardA', 'OrigByte', 'OtherByte', 'CopyByte', 'Latch',
           'OrigWord', 'OtherWord', 'CopyWord', 'ExtendedByte', 'GuardB',
           'OrigFull', 'OtherFull', 'CopyFull', 'WideByte', 'WideWord', 'GuardC')


def source_bytes():
    size = len(SAMPLES)*len(COLUMNS)
    source = f"""program WithBranch;
type
  TItem=record
    Gate,GuardA,OrigByte,OtherByte,CopyByte,Latch:Byte;
    OrigWord,OtherWord,CopyWord,ExtendedByte,GuardB:Word;
    OrigFull,OtherFull,CopyFull,WideByte,WideWord,GuardC:DWord;
  end;
  TText=record Head:string[4]; end;
var
  Results:array[0..{size+1}] of DWord;
  Item:TItem;
  LabelRec:TText;

procedure SelectFields;
begin
  with Item do begin
    if Gate=1 then CopyByte:=OrigByte else CopyByte:=OtherByte;
    if (Gate<>0) then begin CopyWord:=OrigWord; end else CopyWord:=OtherWord;
    if Gate<1 then CopyFull:=OtherFull else begin CopyFull:=OrigFull end;
    if Gate>0 then ExtendedByte:=OrigByte else ExtendedByte:=OtherByte;
    if Gate<=0 then WideByte:=OtherByte else WideByte:=OrigByte;
    if Gate>=1 then WideWord:=OrigWord else WideWord:=OtherWord;
    if OrigByte<>0 then Latch:=OrigByte
  end;
end;

procedure CheckOne(Flag,SmallIn:Byte; HalfIn:Word; FullIn:DWord; Offset:Word);
begin
  Item.Gate:=Flag;
  Item.GuardA:=$A7;
  Item.GuardB:=$BEEF;
  Item.GuardC:=$CAFE3210;
  Item.OrigByte:=SmallIn;
  Item.OrigWord:=HalfIn;
  Item.OrigFull:=FullIn;
  Item.OtherByte:=SmallIn xor $FF;
  Item.OtherWord:=HalfIn xor $FFFF;
  Item.OtherFull:=FullIn xor $FFFFFFFF;
  Item.CopyByte:=$53;
  Item.CopyWord:=$4321;
  Item.CopyFull:=$55443322;
  Item.ExtendedByte:=$FFAA;
  Item.WideByte:=$EEFF0099;
  Item.WideWord:=$AACCDD33;
  Item.Latch:=77;
  SelectFields;
"""
    for i, field in enumerate(COLUMNS):
        source += f'  Results[Offset+{i}]:=Item.{field};\n'
    source += "end;\nbegin\n  LabelRec.Head:='OK';\n"
    for row, (flag, small, half, full) in enumerate(SAMPLES):
        source += f'  CheckOne({flag},{small},{half},${full:08X},{row*len(COLUMNS)});\n'
    source += f"""  Results[{size}]:=Length(LabelRec.Head);
  Results[{size+1}]:=$600D0B02;
  while True do;
end.
"""
    return source.replace('\n','\r\n').encode('ascii')


def reference(flag, small, half, full):
    other8, other16, other32 = 255-small, 65535-half, 0xffffffff-full
    byte, word, dword = (small, half, full) if flag else (other8, other16, other32)
    return [flag, 0xa7, small, other8, byte, small or 77,
            half, other16, word, byte, 0xbeef, full, other32, dword, byte, word, 0xcafe3210]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    WORK.mkdir(parents=True, exist_ok=True)
    source = WORK/'WithBranch.mpas'
    source.write_bytes(source_bytes())
    expected = [n for pair in SAMPLES for n in reference(*pair)] + [2]
    raw = struct.pack('<6B5H6I', *reference(*SAMPLES[-1]))
    files = [source, Path(__file__).resolve(), ROOT/'compat/records.py', ROOT/'compat/with_scopes.py',
             ROOT/'tests/test_with_branch.py', ROOT/'tests/test_with_copy.py', ROOT/'tests/test_with_if.py',
             ROOT/'compat/record_constants.py',
             ROOT/'fpc-arm/source/compiler/ppcrossarm.exe', ROOT/'tests/run_record_layout.py']
    rows = []
    for name in ('STM32G030F6', 'STM32F103RB', 'STM32F401CC', 'STM32F767ZI', 'STM32H743VI'):
        target = get_target(name)
        for profile in ('debug', 'release'):
            out = WORK/name/profile
            info = apc.build(source, [], out, profile, target=name)
            assert digest(out/'WithBranch.bin') == info['sha256']
            values, stats = observe(out, source.stem, len(expected), MARKER, target,
                                    expected_bytes={'Item':raw}, watch_symbols=('_$$_SELECTFIELDS',))
            assert values == expected, (name, profile, values)
            calls = stats['watchedCalls']
            assert list(calls.values()) == [len(SAMPLES)], calls
            assert not stats['unalignedRamAccesses']
            listing = (out/'WithBranch.disasm.txt').read_text()
            # ARMv6-M may encode an internal jump as BL <SelectFields+offset>.
            symbol, = calls
            sites = re.findall(r'^\s*([0-9a-f]+):.*\bbl\s+\w+ <'+re.escape(symbol)+'>', listing, re.M)
            assert len(sites) == 1, sites
            body = listing.split('<'+symbol+'>:', 1)[1].split('\n\n', 1)[0]
            # Exclude literal loads that fetch the address of Item via PC.
            widths = re.findall(r'\b(ldr[bh]?|str[bh]?)(?:eq|ne|cs|cc|hi|ls|lt|gt|le|ge)?(?:\.w)?\s+\w+,\s*\[(?!pc\b)', body)
            expected_ops = []
            for read, write in [('ldrb','strb'), ('ldrh','strh'), ('ldr','str'),
                                ('ldrb','strh'), ('ldrb','str'), ('ldrh','str')]:
                expected_ops.extend(['ldrb', read, write, read, write])
            expected_ops.extend(['ldrb', 'ldrb', 'strb'])  # IF without ELSE
            assert widths == expected_ops, (name, profile, widths)
            assert len(re.findall(r'\bcmp\b', body)) == 7, (name, profile, body)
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
