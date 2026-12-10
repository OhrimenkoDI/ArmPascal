"""Verify legacy Byte-pointer copies and long Char-buffer appends."""

import json
import struct

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP

import apc
import compare_targets as legacy
from compat.targets import get_target
from run_f767_goz_window_legacy_math import write
from run_goz_f401_full import adxl
from run_record_layout import observe
from run_record_strings import native_values


WORK = apc.ROOT / 'build/h7-byte-copy-long-append'
MARKER = 0x600D0076
NAME = 'LongAppendProbe'
PROGRAM = """program LongAppendProbe;
var LongText: string[300];
    Piece: array[7] of Char;
    InBytes, OutBytes: array[0..39] of Byte;
    I: Byte;
    Results: array[0..7] of DWord;
begin
  LongText := 'FIRST_PART';
  Piece := 'BCC';
  LongText := LongText + '://' + Piece + #13 + #10;
  for I := 0 to 39 do InBytes[I] := I+16;
  OutBytes[0] := $A5;
  OutBytes[33] := $5A;
  memcpy(^Byte(@OutBytes[1]), ^Byte(@InBytes[3]), 32);
  Results[0] := Length(LongText);
  Results[1] := Byte(LongText[249]);
  Results[2] := Byte(LongText[250]);
  Results[3] := Byte(LongText[256]);
  Results[4] := Byte(LongText[258]);
  Results[5] := OutBytes[1];
  Results[6] := OutBytes[32];
  Results[7] := $600D0076;
  while true do;
end.
""".replace('FIRST_PART', 'A'*250)
TEXT = b'A'*250 + b'://BCC\r\n\0'
OUT = b'\xA5' + bytes(range(19,51)) + b'\x5A'+b'\0'*6
VALUES = [258, 65, 58, 13, 0, 19, 50]


def check_alias(out, target):
    image = (out/(NAME+'.bin')).read_bytes()
    symbols = {parts[2]: int(parts[0],16)
               for line in (out/(NAME+'.symbols.txt')).read_text().splitlines()
               if len(parts := line.split()) == 3}
    main = symbols['PASCALMAIN']
    copy, = (value for key,value in symbols.items() if key.startswith('MIKROCOMPAT_$$_MIKROMEMCPY$'))
    append, = (value for key,value in symbols.items() if key.startswith('MIKROSTRINGS_$$___APCAPPENDPARTS$'))
    cpu, _ = adxl.prepare_image(image, target, flash_base=target.flash_base, stop_before=main)
    base = target.ram_base+0x1000
    events = []
    cpu.hook_add(UC_HOOK_MEM_WRITE, lambda _c,_a,addr,width,value,_u:
                 events.append((addr-base,width,value)), begin=base, end=base+31)
    sp = cpu.reg_read(UC_ARM_REG_SP)-8
    cpu.reg_write(UC_ARM_REG_SP,sp)

    def call(routine, r0, r1, r2, r3=0, stack=None, *, halt=False):
        for reg, value in ((UC_ARM_REG_R0,r0),(UC_ARM_REG_R1,r1),(UC_ARM_REG_R2,r2),(UC_ARM_REG_R3,r3)):
            cpu.reg_write(reg,value)
        if stack is not None:
            cpu.mem_write(sp,struct.pack('<II',*stack))
        cpu.reg_write(UC_ARM_REG_LR, main|1)
        cpu.emu_start(routine|1,0,count=4000)
        assert cpu.reg_read(UC_ARM_REG_PC)==(symbols['_haltproc'] if halt else main)
        if not halt:
            assert cpu.reg_read(UC_ARM_REG_SP)==sp

    cpu.mem_write(base, bytes(range(32)))
    call(copy,base+1,base,6)
    assert events == [(i,1,0) for i in range(1,7)], events
    assert bytes(cpu.mem_read(base,8)) == b'\0'*7+b'\x07'
    copy_events = list(events)
    events.clear()

    prefix, suffix = base+0x100, base+0x104
    cpu.mem_write(prefix,b'\x02--')
    cpu.mem_write(suffix,b'\x01!')
    cpu.mem_write(base,b'HEAD\0DATA\0'+b'\xAA'*22)
    call(append,base,31,prefix,base+5,(4,suffix))
    assert bytes(cpu.mem_read(base,13)) == b'HEAD--DATA!\0\xAA', events
    assert all(offset>=4 for offset,_,_ in events), events
    append_events = list(events)
    events.clear()

    before = b'HEAD\0DATA\0'+b'\xAA'*22
    cpu.mem_write(base, before)
    halt = symbols['_haltproc']
    cpu.hook_add(UC_HOOK_CODE, lambda uc,_a,_s,_u: uc.emu_stop(), begin=halt, end=halt)
    call(append,base,7,prefix,base+5,(4,suffix),halt=True)
    assert not events and bytes(cpu.mem_read(base,32)) == before
    return {'copyEvents':copy_events,'overlapAppend':append_events,'overflowPreservesDest':True}


def main():
    source = write(WORK / (NAME+'.mpas'), PROGRAM)
    target = get_target('STM32H743VI')
    legacy.WORK = WORK / 'legacy'
    compiler = legacy.prepare_native(target)
    native_out, native = legacy.build_native(compiler,target,source,[],options=('-SSA','-O11111114'),
                                             libraries=('__Lib_String.emcl',))
    reference = native_values(native_out,native,target,compiler,NAME,len(VALUES),MARKER)
    assert reference == VALUES, reference
    report = {'nativeH743': {'values':reference,'binSha256':native['sha256']}, 'targets':{}}
    for part in ('STM32H743VI','STM32H723ZG'):
        target = get_target(part)
        report['targets'][part] = {}
        for profile in ('debug','release'):
            out = WORK / part / profile
            built = apc.build(source,[],out,profile,target=part)
            values, _ = observe(out,NAME,len(VALUES),MARKER,target,{'LongText':TEXT,'OutBytes':OUT})
            assert values == reference, (part,profile,values)
            aliases = check_alias(out,target)
            report['targets'][part][profile] = {
                'values':values, 'aliasChecks':aliases, 'binSha256':built['sha256'],
            }
            print(part, profile, 'long text length', values[0], 'and verified overlapping byte operations', flush=True)
    (WORK/'machine.json').write_text(json.dumps(report,indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
