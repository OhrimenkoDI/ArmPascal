"""Exercise repeated local pointer WITH calls in real ARM binaries under Unicorn."""
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tmp/testdeps')]
from run_record_layout import observe
from check_with_stable import INPUTS, COLUMNS, digest, reference
from compat.targets import get_target
import apc

WORK = ROOT/'build/with-local-ptr'
SAMPLES = INPUTS + INPUTS[::-1]
MARKER = 0x600D0B04


def source_bytes(anonymous):
    size = len(SAMPLES)*len(COLUMNS)
    if anonymous:
        extra_types = ''
        header = """  Offset:Word; Small:Byte; Half:Word; Full:DWord;

procedure StoreLocal;
var Ptr:^TItem;
    Item:TItem;"""
    else:
        extra_types = """  PItem=^TItem;
  TText=record Head:string[4]; end;"""
        header = """  LabelRec:TText;

procedure StoreLocal(Offset:Word;Small:Byte;Half:Word;Full:DWord);
var Item:TItem;
    Ptr:PItem;"""
    source = f"""program WithLocalPtr;
type
  TItem=record
    GuardA,OrigByte,CopyByte,Gate:Byte;
    HalfIn,HalfOut,FromByte,GuardB:Word;
    WideIn,WideOut,GuardC:DWord;
  end;
{extra_types}
var
  Results:array[0..{size+1}] of DWord;
{header}
begin
  Item.OrigByte:=Small;
  Item.HalfIn:=Half;
  Item.WideIn:=Full;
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
        source += f'  Results[Offset+{i}]:=Item.{field};\n'
    source += """end;
begin
"""
    if not anonymous:
        source += "  LabelRec.Head:='OK';\n"
    for i, (small, half, full) in enumerate(SAMPLES):
        offset = i*len(COLUMNS)
        if anonymous:
            source += f'  Offset:={offset}; Small:={small}; Half:={half}; Full:=$' + f'{full:08X}; StoreLocal;\n'
        else:
            source += f'  StoreLocal({offset},{small},{half},' + '$' + f'{full:08X});\n'
    check = 'SizeOf(TItem)' if anonymous else 'Length(LabelRec.Head)'
    source += f"""  Results[{size}]:={check};
  Results[{size+1}]:=$600D0B04;
  while True do;
end.
"""
    return source.replace('\n','\r\n').encode('ascii')


def execute(anonymous):
    work = WORK/('direct' if anonymous else 'named')
    work.mkdir(parents=True, exist_ok=True)
    source = work/'WithLocalPtr.mpas'
    source.write_bytes(source_bytes(anonymous))
    expected = [n for triple in SAMPLES for n in reference(*triple)] + [24 if anonymous else 2]
    files = [source, Path(__file__).resolve(), ROOT/'compat/records.py', ROOT/'compat/with_scopes.py',
             ROOT/'compat/ram_scopes.py', ROOT/'tests/check_with_stable.py',
             ROOT/'fpc-arm/source/compiler/ppcrossarm.exe', ROOT/'tests/run_record_layout.py']
    rows = []
    for name in ('STM32G030F6', 'STM32F103RB', 'STM32F401CC', 'STM32F767ZI', 'STM32H743VI'):
        target = get_target(name)
        for profile in ('debug', 'release'):
            out = work/name/profile
            info = apc.build(source, [], out, profile, target=name)
            assert digest(out/'WithLocalPtr.bin') == info['sha256']
            generated = (out/'generated/WithLocalPtr.pas').read_text()
            assert 'Ptr:=@Item;' in generated and 'with Ptr^ do begin' in generated
            listing = (out/'WithLocalPtr.symbols.txt').read_text()
            assert not any(s.endswith(('_$$_ITEM','_$$_PTR')) for s in listing.splitlines())
            values, stats = observe(out, source.stem, len(expected), MARKER, target,
                                    watch_symbols=('STORELOCAL',))
            assert list(stats['watchedCalls'].values()) == [len(SAMPLES)], stats['watchedCalls']
            assert values == expected, (name, profile, values)
            assert not stats['unalignedRamAccesses']
            asm = (out/'WithLocalPtr.disasm.txt').read_text()
            symbol, = stats['watchedCalls']
            body = asm.split('<'+symbol+'>:\n', 1)[1].split('\n\n', 1)[0]
            counts = {op:len(re.findall(r'\b'+op+r'\b', body))
                      for op in ('strb','ldrb','strh','ldrh','ldr','str','cmp')}
            assert all(counts.values()), counts
            assert re.search(r'\bcmp\s+\w+, #128\b', body)
            for op, offset in (('ldrb',1), ('strb',2), ('ldrh',4), ('strh',6), ('strh',8)):
                assert re.search(rf'\b{op}(?:\.w)?\s+\w+, \[\w+, #{offset}\]', body), (op, offset)
            row = dict(target=name, profile=profile, sha256=info['sha256'], flash=info['flashBytes'],
                       staticRam=info['staticRamBytes'], stack=stats['observedStackBytes'],
                       checks=len(values), calls=stats['watchedCalls'], routineInstructions=counts,
                       instructions=stats['executedInstructions'])
            rows.append(row)
            print(name, profile, row['checks'], row['stack'], flush=True)
    return dict(inputs={p.relative_to(ROOT).as_posix():digest(p) for p in files}, samples=SAMPLES,
                  columns=COLUMNS, expected=expected, hardwareTested=False, rows=rows)


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    report = {'named':execute(False), 'direct':execute(True)}
    (WORK/'verified.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
