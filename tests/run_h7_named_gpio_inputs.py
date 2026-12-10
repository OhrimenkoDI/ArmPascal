'''Check volatile GPIO inputs and Boolean or Byte function results on H7.'''

import json
import struct

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0

import apc
from compat.targets import get_target
from run_f767_goz_window_legacy_math import write
from run_goz_f401_full import adxl


NAME = 'NamedH7Inputs'
WORK = apc.ROOT / 'build/h7-named-gpio-inputs'
SOURCE = '''program NamedH7Inputs;
var OutputFlag: sbit at GPIOE_ODR.B3;
    InputPin: sbit at GPIOB_IDR.B5;
    RawPinState: Byte;
function ReadPin(): Byte;
begin
  Result := InputPin;
end;
function ReadDetect: Boolean;
begin
  Result := ID4_GPIOD_IDR_bit = 1;
end;
procedure Probe;
begin
  OutputFlag := not ID0_GPIOB_IDR_bit;
  if ReadDetect() then OutputFlag := 1;
end;
begin
  Probe;
  RawPinState := ReadPin();
  while true do;
end.
'''
INPUT_B, INPUT_D, OUTPUT_E = 0x58020410, 0x58020C10, 0x58021014


def verify(out, target, pb0, pd4):
    image = (out / (NAME + '.bin')).read_bytes()
    symbols = {parts[2]: int(parts[0],16)
               for line in (out / (NAME + '.symbols.txt')).read_text().splitlines()
               if len(parts:=line.split())==3}
    main = symbols['PASCALMAIN']
    probe, = (value for name,value in symbols.items() if name.endswith('_$$_PROBE'))
    cpu, _ = adxl.prepare_image(image, target, flash_base=target.flash_base, stop_before=main)
    initial = {INPUT_B: 0xAA8A | pb0 | (pb0<<5), INPUT_D: 0xAA00 | (pd4<<4), OUTPUT_E: 0x55AA}
    for address,value in initial.items():
        cpu.mem_write(address, struct.pack('<I',value))
    events = []

    def data(uc, access, address, width, value, _user):
        assert width==4 and address in initial
        read = access==UC_MEM_READ
        if read:
            value, = struct.unpack('<I',uc.mem_read(address,width))
        events.append(('read' if read else 'write',address,value))

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, data, begin=INPUT_B, end=OUTPUT_E+3)
    cpu.reg_write(UC_ARM_REG_LR,main | 1)
    cpu.emu_start(probe | 1,0,count=3000)
    assert cpu.reg_read(UC_ARM_REG_PC)==main
    first = (initial[OUTPUT_E] & ~8) | ((pb0^1)<<3)
    expected = [
        ('read',INPUT_B,initial[INPUT_B]), ('read',OUTPUT_E,initial[OUTPUT_E]),
        ('write',OUTPUT_E,first), ('read',INPUT_D,initial[INPUT_D]),
    ]
    if pd4:
        expected += [('read',OUTPUT_E,first),('write',OUTPUT_E,first | 8)]
    assert events==expected, events

    read_pin, = (value for name,value in symbols.items() if '_$$_READPIN$' in name)
    events.clear()
    cpu.reg_write(UC_ARM_REG_R0,0xDEADBEEF)
    cpu.reg_write(UC_ARM_REG_LR,main | 1)
    cpu.emu_start(read_pin | 1,0,count=1000)
    assert cpu.reg_read(UC_ARM_REG_PC)==main
    assert cpu.reg_read(UC_ARM_REG_R0)==pb0
    assert events==[('read',INPUT_B,initial[INPUT_B])],events
    return expected+events


def main():
    source = write(WORK / (NAME + '.mpas'), SOURCE)
    report = {}
    for part in ('STM32H743VI','STM32H723ZG'):
        target = get_target(part)
        for profile in ('debug','release'):
            out = WORK / part / profile
            built = apc.build(source, [], out, profile, target=part)
            cases = [verify(out,target,pb0,pd4) for pb0 in (0,1) for pd4 in (0,1)]
            report[part+'/'+profile] = {'sha256': built['sha256'], 'cases': cases}
            print(part, profile, sum(map(len,cases)), 'GPIO accesses matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
