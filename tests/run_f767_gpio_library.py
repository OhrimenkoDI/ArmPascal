"""Verify the F767 digital GPIO runtime against archived ARM and a register model."""
import argparse
import hashlib
import itertools
import json
from pathlib import Path
import struct

from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
                     UC_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB)
from unicorn.arm_const import (UC_CPU_ARM_CORTEX_M7, UC_ARM_REG_LR, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_SP, UC_ARM_REG_XPSR)

import apc
from compat.corpus import sha
from compat.targets import get_target
from emulator_version import engine_info
from run_gpio_library import initial, reference, RCC
from run_goz_window_move_audit import IMAGE_SHA256


ROOT = apc.ROOT
WORK = ROOT/'build/f767-window-digital-gpio'
TARGET = get_target('STM32F767ZI')
RETURN = 0x0800FFF0
PORTS = tuple(0x40020000 + i*0x400 for i in range(7))
MASKS = (0, *(1<<i for i in range(16)), 0x4080, 0xFF, 0xFF00, 0xFFFF)
NATIVE_FAST_MASKS = {0xFF, 0xFFFF}
ARCHIVED = {False:0x08006B94, True:0x08006D94}
PROGRAM = """program DigitalGPIOProbe;
begin
  GPIO_Digital_Input(@GPIOA_BASE, _GPIO_PINMASK_4);
  GPIO_Digital_Output(@GPIOB_BASE, _GPIO_PINMASK_7 or _GPIO_PINMASK_14);
  GPIO_Digital_Output(@GPIOC_ODR, _GPIO_PINMASK_11);
  while true do;
end.
"""


def observe(image, entry, case, *, halt=None):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(TARGET.flash_base,0x10000)
    cpu.mem_write(TARGET.flash_base,image)
    cpu.mem_map(TARGET.ram_base,TARGET.ram_bytes)
    cpu.mem_map(0x40020000,0x4000)
    original = initial(case)
    for address,value in original.items():
        cpu.mem_write(address,struct.pack('<I',value))
    for register,value in ((UC_ARM_REG_R0,case.get('arg',case['port'])),
                           (UC_ARM_REG_R1,case['mask']), (UC_ARM_REG_LR,RETURN|1),
                           (UC_ARM_REG_SP,TARGET.ram_base+TARGET.ram_bytes-16),
                           (UC_ARM_REG_XPSR,1<<24)):
        cpu.reg_write(register,value)

    events, stopped = [], []
    def instruction(core,address,_size,_user):
        if address in (RETURN,halt):
            stopped.append(address)
            core.emu_stop()

    def peripheral(core,access,address,width,value,_user):
        assert address in original and width == 4, (case,address,width)
        if access == UC_MEM_WRITE:
            events.append(('write',address,value))
        else:
            events.append(('read',address,int.from_bytes(core.mem_read(address,width),'little')))

    cpu.hook_add(UC_HOOK_CODE,instruction)
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,peripheral,begin=0x40020000,end=0x40023FFF)
    cpu.emu_start(entry|1,0,count=20000)
    assert stopped in ([RETURN],[halt]), (entry,case,stopped)
    registers = {address:struct.unpack('<I',cpu.mem_read(address,4))[0] for address in original}
    return stopped == [RETURN],events,registers


def expected(case):
    registers = initial(case)
    events = []
    def field(address, mask, value):
        old = registers[address]
        new = (old & ~mask) | value
        events.extend((('read',address,old),('write',address,new)))
        registers[address] = new

    base,mask,output = case['port'],case['mask'],case['output']
    field(RCC,0,1<<((base-PORTS[0])//0x400))
    events.append(('read',RCC,registers[RCC]))
    for bit in range(16):
        if not (mask & 1<<bit):
            continue
        shift = 2*bit
        pair = 3<<shift
        field(base,pair,int(output)<<shift)
        if output:
            field(base+8,pair,pair)
            field(base+4,1<<bit,0)
        field(base+12,pair,0)
    return events,registers


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('native_bin',type=Path)
    args = parser.parse_args()
    archived = args.native_bin.read_bytes()
    assert hashlib.sha256(archived).hexdigest() == IMAGE_SHA256
    cases = [dict(port=port,mask=mask,output=output,seed=seed)
             for port,mask,output,seed in itertools.product(PORTS,MASKS,(False,True),(0,1))]
    cases.append(dict(port=PORTS[2],arg=PORTS[2]+20,mask=1<<11,output=True,seed=1))
    negative = [dict(port=PORTS[0],arg=arg,mask=mask,output=output,seed=1)
                for (arg,mask),output in itertools.product(
                    ((0,1),(PORTS[-1]+0x400,1),(PORTS[0]+16,1),(PORTS[0],0x10000)),(False,True))]
    native_rows = []
    pull_deltas = []
    for case in cases:
        returned,trace,state = observe(archived,ARCHIVED[case['output']],case)
        archived_state = reference(case,legacy=case['mask'] in NATIVE_FAST_MASKS)
        assert returned and state == archived_state, (case,state,archived_state)
        assert trace[:2] == expected(case)[0][:2], (case,trace)
        if state != reference(case):
            differing = [a for a in state if state[a] != reference(case)[a]]
            assert case['mask'] in NATIVE_FAST_MASKS and differing == [case['port']+12]
            addr, = differing
            pull_deltas.append({**case,'address':addr,'native':state[addr],'armPascal':reference(case)[addr]})
        native_rows.append(dict(case=case,trace=trace,state=state))

    WORK.mkdir(exist_ok=True,parents=True)
    source = WORK/'DigitalGPIOProbe.mpas'
    source.write_bytes(PROGRAM.replace('\n','\r\n').encode('ascii'))
    reports = {}
    for profile in ('debug','release'):
        out = WORK/profile
        built = apc.build(source,[],out,profile,target=TARGET.name,libraries=['gpio-f767'])
        image = (out/'DigitalGPIOProbe.bin').read_bytes()
        symbols = {parts[2]:int(parts[0],16) for line in (out/'DigitalGPIOProbe.symbols.txt').read_text().splitlines()
                   if len(parts:=line.split()) == 3}
        entries = {}
        for direction,name in ((True,'OUTPUT'),(False,'INPUT')):
            entries[direction], = (address for symbol,address in symbols.items()
                                  if symbol.startswith(f'MIKROGPIOF767_$$_GPIO_DIGITAL_{name}$'))
        events = []
        for case in cases:
            returned,trace,state = observe(image,entries[case['output']],case)
            assert returned and (trace,state) == expected(case), (profile,case,trace,state)
            assert state == reference(case), (case,state)
            events.append(trace)
        for case in negative:
            returned,trace,state = observe(image,entries[case['output']],case,halt=symbols['_haltproc'])
            assert not returned and not trace and state == initial(case), case
        reports[profile] = {'flashBytes':built['flashBytes'],'binSha256':built['sha256'],
                            'disasmSha256':sha(out/'DigitalGPIOProbe.disasm.txt'),
                            'positiveCases':len(cases),'negativeCases':len(negative),
                            'mmioEvents':sum(map(len,events)),
                            'traceSha256':hashlib.sha256(json.dumps(events).encode()).hexdigest()}
        print(profile,reports[profile],flush=True)

    result = {'target':TARGET.name,'nativeImageSha256':IMAGE_SHA256,'nativeEntries':ARCHIVED,
              'emulator':engine_info(),'hardwareTested':False,'profiles':reports,
              'nativeCases':len(native_rows),'nativeBulkPullDifferences':pull_deltas,
              'nativeTraceSha256':hashlib.sha256(json.dumps(native_rows).encode()).hexdigest(),
              'sourceSha256':{name:sha(ROOT/name) for name in
                              ('libraries/stm32/MikroGPIOF767.pas','compat/libraries.py',
                               'tests/run_f767_gpio_library.py')}}
    (WORK/'machine.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(len(pull_deltas),'native bulk-mask pull differences',flush=True)


if __name__ == '__main__':
    main()
