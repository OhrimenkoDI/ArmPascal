"""Verify live unsigned locals around a stable pointer WITH, without hardware."""
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tmp/testdeps')]
from run_record_layout import observe
from check_with_stable import INPUTS, COLUMNS, digest
from compat.targets import get_target
import apc

WORK = ROOT/'build/with-extra-local'
SAMPLES = INPUTS + [(i*97 & 255, i*9973 & 65535, i*0x9E3779B9 & 0xFFFFFFFF)
                    for i in range(1,49)] + INPUTS[::-1]
MARKER = 0x600D0B05
EXTRAS = ('Keep', 'BeforeA', 'BeforeB', 'SavedHalf', 'AfterWide')


def reference(grouped, small, half, full):
    # The WITH overwrites the three input fields after consuming them.
    values = [0xA7, 11, small, 17, 19, half, small, 0xBEEF,
              23, full if small >= 128 else half, 0xCAFE3210, half]
    if grouped:
        values.extend((small ^ 0xA5, small ^ 0x5A, half ^ 0xA55A, full ^ 0x65AC3399))
    return values


def source_bytes(grouped, extras):
    size = len(SAMPLES)*(len(COLUMNS)+len(extras))
    if grouped:
        types = '  TText=record Head:string[4]; end;'
        globals_ = '  LabelRec:TText;'
        locals_ = """  BeforeA,BeforeB:Byte;
  Ptr:^TItem;
  Keep,SavedHalf:Word;
  Item:TItem;
  AfterWide:DWord;"""
        save = """  BeforeA:=Item.OrigByte xor $A5;
  BeforeB:=Item.OrigByte xor $5A;
  SavedHalf:=Item.HalfIn xor $A55A;
  AfterWide:=Item.WideIn xor $65AC3399;"""
    else:
        types = '  PItem=^TItem;'
        globals_ = save = ''
        locals_ = """  Item:TItem;
  Keep:Word;
  Ptr:PItem;"""
    source = f"""program WithExtraLocal;
type
  TItem=record
    GuardA,OrigByte,CopyByte,Gate:Byte;
    HalfIn,HalfOut,FromByte,GuardB:Word;
    WideIn,WideOut,GuardC:DWord;
  end;
{types}
var
  Results:array[0..{size+1}] of DWord;
{globals_}

procedure StoreLocal(Offset:Word;Small:Byte;Half:Word;Full:DWord);
var
{locals_}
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
  Keep:=Item.HalfIn;
{save}
  Ptr:=@Item;
  with Ptr^ do begin
    Gate:=17;
    CopyByte:=OrigByte;
    HalfOut:=HalfIn;
    FromByte:=CopyByte;
    if CopyByte>=128 then WideOut:=WideIn else WideOut:=HalfOut;
    OrigByte:=11;
    HalfIn:=19;
    WideIn:=23;
  end;
"""
    expressions = ['Item.'+field for field in COLUMNS] + list(extras)
    for i, expression in enumerate(expressions):
        source += f'  Results[Offset+{i}]:={expression};\n'
    source += 'end;\nbegin\n'
    if grouped:
        source += "  LabelRec.Head:='OK';\n"
    for i, (small, half, full) in enumerate(SAMPLES):
        source += f'  StoreLocal({i*len(expressions)},{small},{half},' + '$' + f'{full:08X});\n'
    check = 'Length(LabelRec.Head)' if grouped else 'SizeOf(TItem)'
    source += f"""  Results[{size}]:={check};
  Results[{size+1}]:=$600D0B05;
  while True do;
end.
"""
    return source.replace('\n','\r\n').encode('ascii')


def check_routine(out, symbol):
    asm = (out/'WithExtraLocal.disasm.txt').read_text()
    body = asm.split('<'+symbol+'>:\n', 1)[1].split('\n\n', 1)[0]
    counts = {op:len(re.findall(r'\b'+op+r'\b', body))
              for op in ('strb','ldrb','strh','ldrh','ldr','str','cmp')}
    assert all(counts.values()), counts
    assert re.search(r'\bcmp\s+\w+, #128\b', body)
    for op, offset in (('ldrb',1), ('strb',2), ('ldrh',4), ('strh',6), ('strh',8)):
        assert re.search(rf'\b{op}(?:\.w)?\s+\w+, \[\w+, #{offset}\]', body), (op, offset)
    return counts


def execute(grouped):
    work = WORK/('grouped' if grouped else 'single')
    work.mkdir(parents=True, exist_ok=True)
    source = work/'WithExtraLocal.mpas'
    extras = EXTRAS if grouped else EXTRAS[:1]
    source.write_bytes(source_bytes(grouped, extras))
    expected = [n for triple in SAMPLES for n in reference(grouped, *triple)] + [2 if grouped else 24]
    files = [source, Path(__file__).resolve(), ROOT/'compat/records.py', ROOT/'compat/with_scopes.py',
             ROOT/'compat/ram_scopes.py', ROOT/'tests/check_with_stable.py',
             ROOT/'fpc-arm/source/compiler/ppcrossarm.exe', ROOT/'tests/run_record_layout.py']
    rows = []
    for name in ('STM32G030F6', 'STM32F103RB', 'STM32F401CC', 'STM32F767ZI', 'STM32H743VI'):
        target = get_target(name)
        for profile in ('debug', 'release'):
            out = work/name/profile
            info = apc.build(source, [], out, profile, target=name)
            assert digest(out/'WithExtraLocal.bin') == info['sha256']
            generated = (out/'generated/WithExtraLocal.pas').read_text()
            assert 'Ptr:=@Item;' in generated and 'with Ptr^ do begin' in generated
            listing = (out/'WithExtraLocal.symbols.txt').read_text()
            suffixes = tuple('_$$_'+s.upper() for s in ('Item','Ptr')+extras)
            assert not any(s.endswith(suffixes) for s in listing.splitlines())
            values, stats = observe(out, source.stem, len(expected), MARKER, target,
                                    watch_symbols=('STORELOCAL',))
            assert list(stats['watchedCalls'].values()) == [len(SAMPLES)], stats['watchedCalls']
            for i, (actual, wanted) in enumerate(zip(values, expected, strict=True)):
                assert actual == wanted, (name, profile, i, actual, wanted)
            assert not stats['unalignedRamAccesses']
            symbol, = stats['watchedCalls']
            counts = check_routine(out, symbol)
            row = dict(target=name, profile=profile, sha256=info['sha256'], flash=info['flashBytes'],
                       staticRam=info['staticRamBytes'], stack=stats['observedStackBytes'],
                       checks=len(values), calls=stats['watchedCalls'], routineInstructions=counts,
                       instructions=stats['executedInstructions'])
            rows.append(row)
            print(name, profile, row['checks'], row['stack'], flush=True)
    return dict(inputs={p.relative_to(ROOT).as_posix():digest(p) for p in files}, samples=SAMPLES,
                columns=COLUMNS+extras, expected=expected, hardwareTested=False, rows=rows)


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    report = {'single':execute(False), 'grouped':execute(True)}
    (WORK/'verified.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
