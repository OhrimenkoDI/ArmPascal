"""Replay the preserved F767 HAL's direct GPIO alternate-function write."""
import itertools
import json
from pathlib import Path
import re
import struct

from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
                     UC_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB)
from unicorn.arm_const import (UC_CPU_ARM_CORTEX_M7, UC_ARM_REG_LR, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP, UC_ARM_REG_XPSR)

import compare_targets as legacy
from compat.corpus import sha,verify_snapshot
from compat.project import read_source
from compat.targets import get_target


ROOT = legacy.ROOT
WORK = ROOT/'build/f767-window-gpio-af-audit'
PROJECT = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window'
HAL = PROJECT/'Ethernet/HAL_STM32F7xx.mpas'
TARGET = get_target('STM32F767ZI')
RETURN = 0x0800FFF0
PORTS = tuple(0x40020000+0x400*i for i in range(7))
LISTING = ROOT/'legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst'


def observe(image,entry,port,pin,af,seed):
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(TARGET.flash_base,0x10000)
    cpu.mem_write(TARGET.flash_base,image)
    cpu.mem_map(TARGET.ram_base,TARGET.ram_bytes)
    cpu.mem_map(0x40020000,0x3000)
    cpu.mem_write(port+0x20,struct.pack('<II',seed,seed))
    for register,value in ((UC_ARM_REG_R0,port),(UC_ARM_REG_R1,pin),(UC_ARM_REG_R2,af),
                           (UC_ARM_REG_LR,RETURN|1),(UC_ARM_REG_SP,TARGET.ram_base+TARGET.ram_bytes-16),
                           (UC_ARM_REG_XPSR,1<<24)):
        cpu.reg_write(register,value)
    events=[]
    def memory(core,access,address,width,value,_user):
        events.append(('write' if access==UC_MEM_WRITE else 'read',address,width,value))
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory,begin=0x40020000,end=0x40022FFF)
    cpu.emu_start(entry|1,RETURN,count=100)
    shift=(pin%8)*4
    address=port+0x20+(4 if pin>=8 else 0)
    expected=af<<shift
    assert events==[('write',address,4,expected)], (port,pin,af,seed,events)
    assert struct.unpack_from('<I',cpu.mem_read(address^4,4))==(seed,)
    preserve=(seed&~(15<<shift))|expected
    return {'port':port,'pin':pin,'af':af,'seed':seed,'written':expected,'preservingOtherPins':preserve,
            'clobberedOtherPins':expected!=preserve}


def main():
    before=verify_snapshot(PROJECT)
    assert 'gpio_pinafconfig' not in LISTING.read_text(encoding='cp1251').lower()
    raw=read_source(HAL)[0]
    routine,=re.findall(r'(?im)^Procedure GPIO_PinAFConfig\([^\r\n]*\);\r?\n[\s\S]*?^ end;',raw)
    source=WORK/'inputs/GpioAltProbe.mpas'
    source.parent.mkdir(parents=True,exist_ok=True)
    program='program GpioAltProbe;\n'+routine+'\nbegin GPIO_PinAFConfig($40020400,0,3); while true do;end.\n'
    source.write_bytes(program.replace('\r\n','\n').replace('\n','\r\n').encode('cp1251'))
    legacy.WORK=WORK/'native'
    compiler=legacy.prepare_native(TARGET)
    out,built=legacy.build_native(compiler,TARGET,source,[],options=('-SSA','-O11111114'))
    entry,=(r['address'] for r in built['symbols'] if r['name'].lower()=='_gpio_pinafconfig')
    bin_path=out/(source.stem+'.bin')
    cases=[observe(bin_path.read_bytes(),entry,*args)
           for args in itertools.product(PORTS,(0,7,8,15),(0,1,7,15),(0,0x76543210,0x89ABCDEF))]
    assert len(cases)==336 and sum(row['clobberedOtherPins'] for row in cases)==224
    report={'target':TARGET.name,'hardwareAccessed':False,'halSha256':sha(HAL),'nativeBinSha256':sha(bin_path),
            'archiveListingSha256':sha(LISTING),'nativeListingSha256':sha(out/(source.stem+'.lst')),
            'cases':cases,'clobberedCases':224}
    assert verify_snapshot(PROJECT)==before
    (WORK/'cases.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(len(cases),'native GPIO AF probes,',report['clobberedCases'],'clobbered adjacent pin fields')


if __name__=='__main__':
    main()
