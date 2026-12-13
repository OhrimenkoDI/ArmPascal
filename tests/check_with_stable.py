"""Execute the verified stable pointer WITH in Cortex-M binaries, without hardware."""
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

WORK = ROOT/'build/with-stable'
INPUTS = [
    (0, 0, 0), (255, 65535, 0xffffffff), (127, 32767, 0x7fffffff),
    (128, 32768, 0x80000000), (1, 257, 0x00010001), (0xfe, 0xff00, 0xff0000ff),
    (0xa5, 0x1234, 0x89abcdef), (0x80, 0xfedc, 0x01234567),
]
MARKER = 0x600D0B03
COLUMNS = ('GuardA', 'OrigByte', 'CopyByte', 'Gate', 'HalfIn', 'HalfOut', 'FromByte',
           'GuardB', 'WideIn', 'WideOut', 'GuardC')


def source_bytes():
    size = len(INPUTS)*len(COLUMNS)
    source = f"""program WithStable;
type
  TItem=record
    GuardA,OrigByte,CopyByte,Gate:Byte;
    HalfIn,HalfOut,FromByte,GuardB:Word;
    WideIn,WideOut,GuardC:DWord;
  end;
  PItem=^TItem;
  TText=record Head:string[4]; end;
var
  Results:array[0..{size+1}] of DWord;
  Item:TItem;
  Ptr:PItem;
  LabelRec:TText;
  Index,Offset:Word;
begin
  LabelRec.Head:='OK';
  Offset:=0;
  for Index:=0 to {len(INPUTS)-1} do begin
    case Index of
"""
    for i, (small, half, full) in enumerate(INPUTS):
        source += f'      {i}:begin Item.OrigByte:={small}; Item.HalfIn:={half}; Item.WideIn:='
        source += '$'+f'{full:08X}; end;\n'
    source += """    end;
    Item.GuardA:=$A7;
    Item.GuardB:=$BEEF;
    Item.GuardC:=$CAFE3210;
    Item.CopyByte:=$53;
    Item.HalfOut:=$4321;
    Item.FromByte:=$FFAA;
    Item.WideOut:=$EEFF0099;
    Ptr:=@Item;
    with Ptr^ do begin
      Gate:=17;
      CopyByte:=OrigByte;
      HalfOut:=HalfIn;
      FromByte:=CopyByte;
      if CopyByte>=128 then WideOut:=WideIn else WideOut:=HalfOut;
    end;
"""
    for i, field in enumerate(COLUMNS):
        source += f'    Results[Offset+{i}]:=Item.{field};\n'
    source += f"""    Offset:=Offset+{len(COLUMNS)};
  end;
  Results[{size}]:=Length(LabelRec.Head);
  Results[{size+1}]:=$600D0B03;
  while True do;
end.
"""
    return source.replace('\n','\r\n').encode('ascii')


def reference(small, half, full):
    return [0xa7, small, small, 17, half, half, small, 0xbeef,
            full, full if small >= 128 else half, 0xcafe3210]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    WORK.mkdir(parents=True, exist_ok=True)
    source = WORK/'WithStable.mpas'
    source.write_bytes(source_bytes())
    expected = [n for triple in INPUTS for n in reference(*triple)] + [2]
    raw = struct.pack('<4B4H3I', *reference(*INPUTS[-1]))
    files = [source, Path(__file__).resolve(), ROOT/'compat/records.py', ROOT/'compat/with_scopes.py',
             ROOT/'fpc-arm/source/compiler/ppcrossarm.exe', ROOT/'tests/run_record_layout.py']
    rows = []
    for name in ('STM32G030F6', 'STM32F103RB', 'STM32F401CC', 'STM32F767ZI', 'STM32H743VI'):
        target = get_target(name)
        for profile in ('debug', 'release'):
            out = WORK/name/profile
            info = apc.build(source, [], out, profile, target=name)
            assert digest(out/'WithStable.bin') == info['sha256']
            generated = (out/'generated/WithStable.pas').read_text()
            assert 'Ptr:=@Item;' in generated and 'with Ptr^ do begin' in generated
            listing = (out/'WithStable.symbols.txt').read_text()
            item, = [int(s.split()[0], 16) for s in listing.splitlines() if s.endswith('_$$_ITEM')]
            checked = {'Item':raw}
            if any(s.endswith('_$$_PTR') for s in listing.splitlines()):
                checked['Ptr'] = struct.pack('<I', item)
            else:
                assert profile == 'release'  # Register allocation can remove Ptr from RAM.
            values, stats = observe(out, source.stem, len(expected), MARKER, target, expected_bytes=checked)
            assert values == expected, (name, profile, values)
            assert not stats['unalignedRamAccesses']
            asm = (out/'WithStable.disasm.txt').read_text()
            assert all(re.search(r'\b'+op+r'\b', asm) for op in ('strb','ldrb','strh','ldrh','ldr','str'))
            row = dict(target=name, profile=profile, sha256=info['sha256'], flash=info['flashBytes'],
                       staticRam=info['staticRamBytes'], stack=stats['observedStackBytes'],
                       checks=len(values), itemAddress=hex(item), memory=stats['rawRecordBytes'],
                       instructions=stats['executedInstructions'])
            rows.append(row)
            print(name, profile, row['checks'], row['stack'], flush=True)
    report = dict(inputs={p.relative_to(ROOT).as_posix():digest(p) for p in files}, samples=INPUTS,
                  columns=COLUMNS, expected=expected, hardwareTested=False, rows=rows)
    (WORK/'verified.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
