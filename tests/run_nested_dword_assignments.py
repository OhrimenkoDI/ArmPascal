"""Check nested DWord assignments and their SRAM transactions across ARM targets."""

import json
import struct

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_XPSR

import apc
from compat.targets import TARGETS
from run_f767_goz_window_legacy_math import write
from compare_targets import machine


NAME = 'NestedDWordProbe'
WORK = apc.ROOT / 'build/nested-dword-assignments'
MARKER = 0x600D00A0
STORAGE = '''unit NestedStorage;
type TInner = record Before, Flags, After: DWord; end;
     TOuter = record Inner: TInner; end;
var SharedItem: TOuter;
implementation
end.
'''
SOURCE = '''program NestedDWordProbe;
uses NestedStorage;
type TLocalInner = record Before, Flags, After: DWord; end;
     TLocalOuter = record Inner: TLocalInner; end;
var GlobalItem: TLocalOuter;
    Results: array[0..8] of DWord;

procedure SetThroughVar(var Item: TLocalOuter; Payload: DWord);
begin
  Item.Inner.Flags.0 := Payload <> 0;
end;

procedure SetLocal(Payload: DWord);
var Item: TLocalOuter;
begin
  Item.Inner.Before := $12345678;
  Item.Inner.Flags := $AA55AA54;
  Item.Inner.After := $ABCDEF01;
  Results[2] := DWord(@Item.Inner.Flags);
  Item.Inner.Flags.B0 := Payload;
  Results[5] := Item.Inner.Flags;
  Results[6] := Item.Inner.Before;
  Results[7] := Item.Inner.After;
end;

begin
  GlobalItem.Inner.Flags := $2155AA04;
  SharedItem.Inner.Flags := $DEADBEEF;
  Results[0] := DWord(@GlobalItem.Inner.Flags);
  Results[1] := DWord(@SharedItem.Inner.Flags);
  GlobalItem.Inner.Flags.B31 := 1;
  SharedItem.Inner.Flags.31 := 0;
  SetLocal(3);
  SetThroughVar(GlobalItem, 3);
  Results[3] := GlobalItem.Inner.Flags;
  Results[4] := SharedItem.Inner.Flags;
  Results[8] := $600D00A0;
  while true do;
end.
'''


def verify(output, target):
    image = (output / (NAME + '.bin')).read_bytes()
    symbols = {parts[2]: int(parts[0], 16)
               for line in (output / (NAME + '.symbols.txt')).read_text().splitlines()
               if len(parts := line.split()) == 3}
    result, = (value for name, value in symbols.items() if name.endswith('_$$_RESULTS'))
    main = symbols['PASCALMAIN']
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    config = machine(target)
    cpu.ctl_set_cpu_model(config['cpuModel'])
    for base, size in config['regions']:
        cpu.mem_map(base, size)
    cpu.mem_write(target.flash_base, image)
    stack, reset = struct.unpack_from('<II', image)
    cpu.reg_write(UC_ARM_REG_SP, stack)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    cpu.emu_start(reset, main, count=400000)
    assert cpu.reg_read(UC_ARM_REG_PC) == main
    events = []
    finished = []

    def memory(uc, access, addr, width, value, _user):
        read = access == UC_MEM_READ
        if addr == result + 32 and not read and value == MARKER:
            finished.append(True)
            uc.emu_stop()
        if 0x22000000 <= addr < 0x24000000:
            assert not read and width == 4
            offset = addr - 0x22000000
            word = (offset >> 5) & ~3 | 0x20000000
            bit = ((offset >> 2) & 31)
            prior = int.from_bytes(uc.mem_read(word, 4), 'little')
            uc.mem_write(word, ((prior & ~(1 << bit)) | ((value & 1) << bit)).to_bytes(4, 'little'))
            events.append(('alias', word, width, bit, value))
        elif uc.reg_read(UC_ARM_REG_PC) in accessors:
            if read:
                value = int.from_bytes(uc.mem_read(addr, width), 'little')
            events.append(('read' if read else 'write', addr, width, value))

    bitband = target.cpu == 'cortex-m4'
    accessors = {value for name, value in symbols.items() if '_$$_READ32$' in name or '_$$_WRITE32$' in name}
    if bitband:
        cpu.mem_map(0x22000000, 0x02000000)
    else:
        assert len(accessors) == 2, accessors
    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, memory)
    cpu.emu_start(main | 1, 0, count=10000)
    assert finished == [True]
    global_word, shared_word, local_word, *values = struct.unpack('<9I', cpu.mem_read(result, 36))
    assert len({global_word, shared_word, local_word}) == 3
    assert all(target.ram_base <= address <= target.stack_top - 4
               for address in (global_word, shared_word, local_word))
    assert values == [0xA155AA05, 0x5EADBEEF, 0xAA55AA55, 0x12345678, 0xABCDEF01, MARKER], values
    if bitband:
        expected = [('alias', global_word, 4, 31, 1), ('alias', shared_word, 4, 31, 0),
                    ('alias', local_word, 4, 0, 3), ('alias', global_word, 4, 0, 1)]
    else:
        expected = [('read', global_word, 4, 0x2155AA04), ('write', global_word, 4, 0xA155AA04),
                    ('read', shared_word, 4, 0xDEADBEEF), ('write', shared_word, 4, 0x5EADBEEF),
                    ('read', local_word, 4, 0xAA55AA54), ('write', local_word, 4, 0xAA55AA55),
                    ('read', global_word, 4, 0xA155AA04), ('write', global_word, 4, 0xA155AA05)]
    assert events == expected, (target.name, events, expected)
    return events


def main():
    source = write(WORK / (NAME + '.mpas'), SOURCE)
    unit = write(WORK / 'NestedStorage.mpas', STORAGE)
    report = {}
    for name in ('STM32H743VI', 'STM32H723ZG', 'STM32F767ZI', 'STM32F401RC', 'STM32F103RB', 'STM32G030F6'):
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            built = apc.build(source, [unit], out, profile, target=name)
            events = verify(out, TARGETS[name])
            report[name + '/' + profile] = {'binSha256': built['sha256'], 'events': events}
            print(name, profile, len(events), 'verified SRAM transactions', flush=True)
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
