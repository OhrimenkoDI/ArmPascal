"""Check the word accesses and NOP order in the GOZ-Window RCC wrappers."""
import argparse
import hashlib
import itertools
import json
from pathlib import Path
import re
import struct

from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
                     UC_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB)
from unicorn.arm_const import (UC_CPU_ARM_CORTEX_M7, UC_ARM_REG_LR, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP, UC_ARM_REG_XPSR)

import apc
import compare_targets as legacy
from compat.corpus import sha
from compat.goz_window_hal_rcc import CONFIG_REGISTER,ENABLE_REGISTERS,FIELDS,FIX
from compat.targets import get_target
from run_goz_window_move_audit import IMAGE_SHA256


ROOT=apc.ROOT
WORK=ROOT/'build/f767-window-hal-rcc'
CORE=get_target('STM32F767ZI')
RETURN=0x0800FFF0
REGISTERS=(CONFIG_REGISTER,*ENABLE_REGISTERS.values())
SEEDS=(0,0xFFFFFFFF,0xA55A5AA5,0x12345678)
NATIVE={
    'GPIOA':0x080014A8,'GPIOB':0x08001494,'GPIOC':0x08001480,'GPIOG':0x08001630,
    'SYSCFG':0x080005CC,'ETHMAC':0x080005B8,'ETHMACTX':0x0800023C,'ETHMACRX':0x08000264,
    'ETH':0x080014BC,
}
GATES={name[:-2].upper():(bus,1<<bit) for name,(bus,bit) in FIELDS.items() if name!='syscfgen'}
GATES['SYSCFG']=('apb2',1<<14)
CALLS={name:f'__HAL_RCC_{name}_CLK_ENABLE' for name in (*GATES,'ETH')}


def observe(image,entry,seed,args=(),halt=None):
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(CORE.flash_base,0x10000)
    cpu.mem_write(CORE.flash_base,image)
    cpu.mem_map(CORE.ram_base,CORE.ram_bytes)
    cpu.mem_map(0x40023000,0x1000)
    for address in REGISTERS:
        cpu.mem_write(address,struct.pack('<I',seed))
    for register,value in ((UC_ARM_REG_LR,RETURN|1),(UC_ARM_REG_SP,CORE.ram_base+CORE.ram_bytes-16),
                           (UC_ARM_REG_XPSR,1<<24),*zip((UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2),args)):
        cpu.reg_write(register,value)

    events,stopped=[],[]
    def instruction(core,address,width,_user):
        if address in (RETURN,halt):
            stopped.append(address)
            core.emu_stop()
        elif width==2 and bytes(core.mem_read(address,2)) in (b'\x00\xBF',b'\xC0\x46'):
            events.append(('nop',))
    def peripheral(core,access,address,width,value,_user):
        assert address in REGISTERS and width==4,(address,width)
        if access==UC_MEM_WRITE:
            events.append(('write',address,value))
        else:
            events.append(('read',address,int.from_bytes(core.mem_read(address,4),'little')))
    cpu.hook_add(UC_HOOK_CODE,instruction)
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,peripheral,begin=0x40023000,end=0x40023FFF)
    cpu.emu_start(entry|1,0,count=2000)
    assert stopped in ([RETURN],[halt]),(entry,stopped)
    return stopped==[RETURN],events


def gate_trace(name,seed):
    sequence=('ETHMAC','ETHMACTX','ETHMACRX') if name=='ETH' else (name,)
    events=[]
    for gate in sequence:
        bus,mask=GATES[gate]
        address=ENABLE_REGISTERS[bus]
        events.extend((('read',address,seed),('write',address,seed|mask),('nop',)))
        seed|=mask
    return True,events


def update_trace(address,seed,clear,value):
    return True,[('read',address,seed),('write',address,(seed&~clear)|value)]


def probe_text(generated):
    lines=['program GozWindowClockProbe;','uses APCGozWindowRCC;']
    procedures=(*CALLS.values(),*(f'RCC_{bus.upper()}PeriphClockCmd' for bus in ENABLE_REGISTERS))
    for name in procedures:
        header=re.escape(name)+r'\s*\('
        matches=re.findall(r'(?ims)^\s*procedure\s+'+header+r'[^\r\n]*\n\s*begin\b.*?^\s?end;',generated)
        assert len(matches)==1,(name,len(matches))
        lines.append(matches[0])
    lines.append('begin')
    lines.extend(f'{name}();' for name in CALLS.values())
    lines.extend(f'RCC_{bus.upper()}PeriphClockCmd(1,True);' for bus in ENABLE_REGISTERS)
    lines.extend(('APCGozWindowRCC.UpdateClockRegister($40023808,7,3);','while true do;','end.'))
    return '\n'.join(lines)+'\n'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('native_bin',type=Path)
    parser.add_argument('--generated-hal',type=Path,default=WORK/'full-release/generated/HAL_STM32F7xx.pas')
    args=parser.parse_args()
    archived=args.native_bin.read_bytes()
    assert sha(args.native_bin)==IMAGE_SHA256
    device,_,_=legacy.native_config(CORE)
    definitions=legacy.sizes.IDE/'Defs'/(device+'.mpas')
    text=definitions.read_text(encoding='cp1251')
    for register,address in {'CFGR':CONFIG_REGISTER,**{bus.upper()+'ENR':a for bus,a in ENABLE_REGISTERS.items()}}.items():
        assert re.search(fr'(?i)RCC_{register}\s*:\s*dword;\s*absolute\s*0x{address:08x}\b',text)
    native_checks=0
    for (name,entry),seed in itertools.product(NATIVE.items(),SEEDS):
        assert observe(archived,entry,seed)==gate_trace(name,seed),(name,seed)
        native_checks+=1
    for seed in SEEDS:
        assert observe(archived,0x080008FC,seed,(CONFIG_REGISTER,0x70300000,0x200000)) == update_trace(
            CONFIG_REGISTER,seed,0x70300000,0x200000)
        native_checks+=1

    source=WORK/'GozWindowClockProbe.mpas'
    source.write_bytes(probe_text(args.generated_hal.read_text(encoding='utf-8')).replace('\n','\r\n').encode('ascii'))
    results={}
    for profile in ('debug','release'):
        out=WORK/profile
        apc.build(source,[],out,profile,target=CORE.name)
        image=(out/(source.stem+'.bin')).read_bytes()
        symbols={p[2]:int(p[0],16) for line in (out/(source.stem+'.symbols.txt')).read_text().splitlines()
                 if len(p:=line.split())==3}
        def entry(name):
            address,=(value for symbol,value in symbols.items()
                      if symbol.split('_$$_')[-1].split('$')[0]==name.upper())
            return address
        events=[]
        for (gate,name),seed in itertools.product(CALLS.items(),SEEDS):
            trace=observe(image,entry(name),seed)
            assert trace==gate_trace(gate,seed),(gate,seed,trace)
            events.append(trace)
        for (bus,address),enabled,seed in itertools.product(ENABLE_REGISTERS.items(),(0,1),SEEDS):
            mask=0x80A50003
            expected=update_trace(address,seed,0 if enabled else mask,mask if enabled else 0)
            trace=observe(image,entry(f'RCC_{bus}PeriphClockCmd'),seed,(mask,enabled))
            assert trace==expected,(bus,seed,enabled,trace)
            events.append(trace)
        routine=entry('UpdateClockRegister')
        for address,seed in itertools.product(REGISTERS,SEEDS):
            trace=observe(image,routine,seed,(address,0x70300000,0x200000))
            assert trace==update_trace(address,seed,0x70300000,0x200000)
            events.append(trace)
        for address in (0x40023800,0x40023809,0xffffffff):
            assert observe(image,routine,0,(address,0,1),halt=symbols['_haltproc'])==(False,[])
        results[profile]={'positiveCases':len(events),'negativeCases':3,
                          'traceSha256':hashlib.sha256(json.dumps(events).encode()).hexdigest(),
                          'binSha256':sha(out/(source.stem+'.bin')),'disasmSha256':sha(out/(source.stem+'.disasm.txt'))}
        print(profile,results[profile],flush=True)

    result={'fix':FIX,'target':CORE.name,'nativeCases':native_checks,'nativeImageSha256':IMAGE_SHA256,
            'deviceDefinitionSha256':sha(definitions),'generatedHalSha256':sha(args.generated_hal),
            'profiles':results,'hardwareAccessed':False}
    (WORK/'machine.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
