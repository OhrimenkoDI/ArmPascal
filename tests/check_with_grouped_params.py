"""Compare grouped and separate value parameters at ARM entry and after WITH."""
import json
from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tmp/testdeps')]
from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE,
                     UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_PROT_READ, UC_PROT_EXEC)
from unicorn import arm_const as arm
from check_with_extra_local import SAMPLES
from check_with_stable import digest
from compare_targets import machine
from compat.targets import get_target
import apc

WORK = ROOT/'build/with-grouped-params'
NAME = 'GroupedParams'
MARKER = 0x600D0B06
GROUPED = 'Offset,Lower,Upper:Word;First,Second:Byte;BeforeWide,AfterWide:DWord;Tag:Word'
SEPARATE = 'Offset:Word;Lower:Word;Upper:Word;First:Byte;Second:Byte;BeforeWide:DWord;AfterWide:DWord;Tag:Word'
FIELDS = ('ByteA', 'ByteB', 'CopyByte', 'Guard', 'HalfA', 'HalfB', 'CopyHalf',
          'Widened', 'WideA', 'WideB', 'Chosen')
EXTRAS = ('SavedByte', 'SavedHalf', 'SavedWide', 'Tag')
STRIDE = len(FIELDS) + len(EXTRAS)
ARGUMENTS = [(i*STRIDE, half, half ^ 0xBEEF, small, small ^ 0xFF,
              full, full ^ 0xAABBCCDD, (i*4099 + 1) & 0xFFFF)
             for i, (small, half, full) in enumerate(SAMPLES)]


def expected_values():
    result = []
    for offset, low, high, first, second, before, after, tag in ARGUMENTS:
        assert len(result) == offset
        result.extend((first, second, second, 17, low, high, low, first, before, after,
                       before if first >= 128 else after, second, high, after, tag))
    return result + [2]


def source_bytes(header):
    size = STRIDE*len(ARGUMENTS)
    source = f"""program GroupedParams;
type
  TItem=record
    ByteA,ByteB,CopyByte,Guard:Byte;
    HalfA,HalfB,CopyHalf,Widened:Word;
    WideA,WideB,Chosen:DWord;
  end;
  PItem=^TItem;
  TText=record Head:string[4]; end;
var
  Results:array[0..{size+1}] of DWord;
  LabelRec:TText;

procedure StoreGrouped({header});
var
  SavedByte:Byte;
  Item:TItem;
  SavedHalf:Word;
  Ptr:PItem;
  SavedWide:DWord;
begin
  SavedByte:=Second;
  SavedHalf:=Upper;
  SavedWide:=AfterWide;
  Item.ByteA:=First;
  Item.ByteB:=Second;
  Item.HalfA:=Lower;
  Item.HalfB:=Upper;
  Item.WideA:=BeforeWide;
  Item.WideB:=AfterWide;
  Ptr:=@Item;
  with Ptr^ do begin
    Guard:=17;
    CopyByte:=ByteB;
    CopyHalf:=HalfA;
    Widened:=ByteA;
    if ByteA>=128 then Chosen:=WideA else Chosen:=WideB;
  end;
"""
    expressions = ['Item.'+field for field in FIELDS] + list(EXTRAS)
    for i, expression in enumerate(expressions):
        source += f'  Results[Offset+{i}]:={expression};\n'
    source += "end;\nbegin\n  LabelRec.Head:='OK';\n"
    for args in ARGUMENTS:
        literals = [f'\x24{n:08X}' if i in (5,6) else str(n) for i,n in enumerate(args)]
        source += '  StoreGrouped('+','.join(literals)+');\n'
    source += f"""  Results[{size}]:=Length(LabelRec.Head);
  Results[{size+1}]:=$600D0B06;
  while True do;
end.
"""
    return source.replace('\n','\r\n').encode('ascii')


def observe(out, target, expected):
    config = machine(target)
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(config['cpuModel'])
    for base, size in config['regions']:
        cpu.mem_map(base, size)
    for base, size in config['ramRegions']:
        cpu.mem_write(base, b'\xa5'*size)
    image = (out/(NAME+'.bin')).read_bytes()
    cpu.mem_write(target.flash_base, image)
    cpu.mem_protect(target.flash_base, target.flash_bytes, UC_PROT_READ | UC_PROT_EXEC)
    symbols = {parts[2]:int(parts[0],16) for line in (out/(NAME+'.symbols.txt')).read_text().splitlines()
               if len(parts := line.split()) == 3}
    symbol, = [name for name in symbols if '_$$_STOREGROUPED$' in name]
    results, = [value for name,value in symbols.items() if name.endswith('_$$_RESULTS')]
    entry = symbols[symbol]
    initial_sp, reset = struct.unpack_from('<II', image)
    cpu.reg_write(arm.UC_ARM_REG_SP, initial_sp)
    cpu.reg_write(arm.UC_ARM_REG_XPSR, 1 << 24)
    calls, alignments, done = [], set(), []
    padding = set()
    first_stack = []
    minimum_sp = initial_sp

    def code(uc, pc, width, user):
        nonlocal minimum_sp
        sp = uc.reg_read(arm.UC_ARM_REG_SP)
        minimum_sp = min(minimum_sp, sp)
        if pc == entry:
            regs = (arm.UC_ARM_REG_R0, arm.UC_ARM_REG_R1, arm.UC_ARM_REG_R2, arm.UC_ARM_REG_R3)
            # Each stack slot is four bytes wide. Byte and Word use only
            # their declared width at the low address, leaving padding.
            slots = bytes(uc.mem_read(sp, 16))
            if not calls:
                first_stack.append(slots.hex())
            padding.add((slots[1:4] + slots[14:16]).hex())
            args = tuple(uc.reg_read(reg) for reg in regs) + struct.unpack('<B3xIIH2x', slots)
            calls.append(args)
            alignments.add(sp % 8)

    def access(uc, action, addr, size, value, user):
        if target.ram_base <= addr < target.ram_base+target.ram_bytes:
            assert addr % min(size,4) == 0, (hex(addr),size)
        if action != UC_MEM_READ and addr == results + len(expected)*4 and size == 4 and value == MARKER:
            done.append(value)
            uc.emu_stop()

    cpu.hook_add(UC_HOOK_CODE, code)
    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, access)
    cpu.emu_start(reset, 0, count=2000000)
    assert done == [MARKER]
    for i, (args, wanted) in enumerate(zip(calls, ARGUMENTS, strict=True)):
        assert args == wanted, (i,args,wanted)
    values = struct.unpack(f'<{len(expected)}I', cpu.mem_read(results, len(expected)*4))
    for i, (value, wanted) in enumerate(zip(values, expected, strict=True)):
        assert value == wanted, (i,value,wanted)
    asm = (out/(NAME+'.disasm.txt')).read_text()
    body = asm.split('<'+symbol+'>:\n', 1)[1].split('\n\n', 1)[0]
    assert re.search(r'\bcmp\s+\w+, #128\b', body)
    for op, offset in (('ldrb',1), ('strb',2), ('ldrh',4), ('strh',8)):
        assert re.search(rf'\b{op}(?:\.w)?\s+\w+, \[\w+, #{offset}\]', body), (op,offset)
    return dict(entry=hex(entry), symbol=symbol, calls=len(calls), argumentChecks=len(calls)*8,
                resultChecks=len(values), stackBytes=initial_sp-minimum_sp, spMod8=sorted(alignments),
                firstStackSlotsHex=first_stack[0], stackPaddingHex=sorted(padding))


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    expected = expected_values()
    files = [Path(__file__).resolve(), ROOT/'tests/check_with_extra_local.py',
             ROOT/'tests/check_with_stable.py', ROOT/'tests/compare_targets.py',
             ROOT/'compat/with_scopes.py', ROOT/'compat/records.py', ROOT/'compat/ram_scopes.py',
             ROOT/'fpc-arm/source/compiler/ppcrossarm.exe']
    sources = {}
    for case, header in (('grouped',GROUPED), ('separate',SEPARATE)):
        base = WORK/case
        base.mkdir(parents=True,exist_ok=True)
        source = base/(NAME+'.mpas')
        source.write_bytes(source_bytes(header))
        files.append(source)
        sources[case] = source
    rows = []
    for name in ('STM32G030F6', 'STM32F103RB', 'STM32F401CC', 'STM32F767ZI', 'STM32H743VI'):
        target = get_target(name)
        for profile in ('debug', 'release'):
            cases = {}
            for case, source in sources.items():
                out = source.parent/name/profile
                info = apc.build(source, [], out, profile, target=name)
                assert digest(out/(NAME+'.bin')) == info['sha256']
                generated = (out/'generated'/(NAME+'.pas')).read_text()
                assert 'Ptr:=@Item;' in generated and 'with Ptr^ do begin' in generated
                assert (GROUPED if case == 'grouped' else SEPARATE) in generated
                stats = observe(out, target, expected)
                cases[case] = dict(sha256=info['sha256'], flash=info['flashBytes'],
                                   staticRam=info['staticRamBytes'], **stats)
            identical = cases['grouped']['sha256'] == cases['separate']['sha256']
            assert identical, (name,profile,cases)
            rows.append(dict(target=name, profile=profile, identicalBin=identical, cases=cases))
            print(name, profile, cases['grouped']['spMod8'], flush=True)
    report = dict(inputs={p.relative_to(ROOT).as_posix():digest(p) for p in files},
                  hardwareTested=False, arguments=ARGUMENTS, resultColumns=FIELDS+EXTRAS,
                  expected=expected, rows=rows)
    (WORK/'verified.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
