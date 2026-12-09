"""Replay five peripheral families after lowering GOZ-Window HAL word pointers."""
import itertools
import json
from pathlib import Path
import re
import struct

from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
                     UC_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB)
from unicorn.arm_const import (UC_CPU_ARM_CORTEX_M7, UC_ARM_REG_LR, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP, UC_ARM_REG_XPSR)

import apc
import compare_targets as legacy
from compat.corpus import sha, verify_snapshot
from compat.project import read_source
from compat.targets import get_target


ROOT = apc.ROOT
WORK = ROOT/'build/f767-window-hal-word-pointers'
PROJECT = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window'
HAL = PROJECT/'Ethernet/HAL_STM32F7xx.mpas'
FULL = WORK/'full-release/generated/HAL_STM32F7xx.pas'
TARGET = get_target('STM32F767ZI')
RETURN = 0x0800FFF0
NO_ARGS = {
    'TIM_Cmd': (0x40000400, 0, 1),
    'DMA_Cmd': (0x40026088, 0, 1),
    'SPI_Cmd': (0x40013000, 0, 0x40),
}
SEEDS = (0,0xF23400FF,0x87654321,0xFFFFFFFF)
CONSTANTS = {
    'TIM_CR_CEN': ('Word',1),
    'DMA_SxCR_EN': ('DWord',1),
    'SPI_CR1_SPE': ('Word',0x40),
}
PROCS = (*NO_ARGS,'GPIO_PinAFConfig','USART_DMACmd','TIM_ClearITPendingBit')


def fixture(source):
    begin=source.lower().index('implementation')
    body=[]
    for name in PROCS:
        pattern=fr'(?im)^Procedure {re.escape(name)}\s*\([^\r\n]*\);'
        routine=re.search(pattern,source[begin:])
        assert routine,name
        scope=source[begin+routine.start():]
        stop=re.search(r'(?im)^ end;',scope)
        assert stop,name
        body.append(scope[:stop.end()])
    return '\n'.join(body)


def write(path,source):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(source.replace('\r\n','\n').replace('\n','\r\n').encode('cp1251'))
    return path


def program(path,source):
    constants='\n'.join(f'{name}:{kind}={value};' for name,(kind,value) in CONSTANTS.items())
    calls='\n'.join(f'{name}(0, False);' for name in NO_ARGS)
    # The calls retain each function. Execution in the probe starts at its entry point.
    return write(path,f"""program HalWordPointerProbe;
const
{constants}
{fixture(source)}
begin
{calls}
  GPIO_PinAFConfig(0,0,0);
  USART_DMACmd(0,0,False);
  TIM_ClearITPendingBit(0,0);
  while true do;
end.
""")


def observe(image,entry,args,address,seed):
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(TARGET.flash_base,0x10000)
    cpu.mem_write(TARGET.flash_base,image)
    cpu.mem_map(TARGET.ram_base,TARGET.ram_bytes)
    cpu.mem_map(address&~0xfff,0x1000)
    cpu.mem_write(address,struct.pack('<I',seed))
    for register,value in ((UC_ARM_REG_LR,RETURN|1),(UC_ARM_REG_SP,TARGET.ram_base+TARGET.ram_bytes-16),
                           (UC_ARM_REG_XPSR,1<<24),*zip((UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2),args)):
        cpu.reg_write(register,value)

    events=[]
    def memory(core,access,reg,width,value,_user):
        assert reg==address and width==4,(address,reg,width)
        if access==UC_MEM_WRITE:
            events.append(('write',reg,width,value))
        else:
            events.append(('read',reg,width,int.from_bytes(core.mem_read(reg,width),'little')))
    page=address&~0xfff
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory,begin=page,end=page+0xfff)
    cpu.emu_start(entry|1,RETURN,count=1000)
    assert events
    return events


def scenarios():
    for (name,(base,ofs,mask)),enable,seed in itertools.product(NO_ARGS.items(),(0,1),SEEDS):
        address=base+ofs
        changed=(seed|mask) if enable else (seed&~mask)
        yield name,(base,enable),address,seed,[('read',address,4,seed),('write',address,4,changed)]
    for pin,seed in itertools.product((0,7,8,15),SEEDS):
        address=0x40020420+4*(pin//8)
        yield 'GPIO_PinAFConfig',(0x40020400,pin,11),address,seed,[('write',address,4,11<<(4*(pin%8)))]
    for mode,seed in itertools.product((0,1),SEEDS):
        address=0x40004414
        yield 'USART_DMACmd',(0x40004400,0x40,mode),address,seed,[('read',address,4,seed),('write',address,4,(seed|0x40) if mode else (seed&~0x40))]
    for seed in SEEDS:
        address=0x40000410
        yield 'TIM_ClearITPendingBit',(0x40000400,3),address,seed,[('write',address,4,0xFFFFFFFC)]


def main():
    before=verify_snapshot(PROJECT)
    native_src=program(WORK/'native-input/HalWordPointerProbe.mpas',read_source(HAL)[0])
    arm_src=program(WORK/'inputs/HalWordPointerProbe.mpas',FULL.read_text(encoding='utf-8'))
    legacy.WORK=WORK/'native'
    compiler=legacy.prepare_native(TARGET)
    native,built=legacy.build_native(compiler,TARGET,native_src,[],options=('-SSA','-O11111114'))
    old=(native/(native_src.stem+'.bin')).read_bytes()
    native_symbols={r['name'].lower().lstrip('_'):r['address'] for r in built['symbols']}
    cases=list(scenarios())
    observations = []
    width_differences = []
    for name,args,address,seed,expected in cases:
        actual_args=list(args)
        if name in (*NO_ARGS,"USART_DMACmd") and actual_args[-1]:
            actual_args[-1]=0xFFFFFFFF
        trace=observe(old,native_symbols[name.lower()],actual_args,address,seed)
        word_not = name=='TIM_ClearITPendingBit' or (name in ('TIM_Cmd','SPI_Cmd','USART_DMACmd') and not args[-1])
        native_expected = list(expected)
        if word_not:
            op,reg,width,value = native_expected[-1]
            native_expected[-1] = (op,reg,width,value & 0xFFFF)
        assert trace==native_expected,(name,args,seed,trace,native_expected)
        observations.append(trace)
        if native_expected!=expected:
            width_differences.append({'routine':name,'seed':seed,'written':trace[-1][-1],
                                      'writeWith32BitMask':expected[-1][-1]})
    assert len(width_differences)==13
    result={'target':TARGET.name,'hardwareAccessed':False,'nativeBinSha256':sha(native/(native_src.stem+'.bin')),
            'nativeListingSha256':sha(native/(native_src.stem+'.lst')),'generatedHalSha256':sha(FULL),
            'cases':len(cases),'wordMaskDifferences':width_differences,'profiles':{}}
    for profile in ('debug','release'):
        out=WORK/profile
        built=apc.build(arm_src,[],out,profile,target=TARGET.name)
        image=(out/(arm_src.stem+'.bin')).read_bytes()
        symbols={p[2]:int(p[0],16) for line in (out/(arm_src.stem+'.symbols.txt')).read_text().splitlines()
                 if len(p:=line.split())==3}
        for (name,args,address,seed,_),expected in zip(cases,observations):
            entry,=(v for k,v in symbols.items() if k.split('_$$_')[-1].split('$')[0]==name.upper())
            trace=observe(image,entry,args,address,seed)
            assert trace==expected,(profile,name,args,seed,trace,expected)
        result['profiles'][profile]={'cases':len(cases),'binSha256':built['sha256'],
                                     'disasmSha256':sha(out/(arm_src.stem+'.disasm.txt'))}
        print(profile,len(cases),'matched MMIO traces',flush=True)
    assert verify_snapshot(PROJECT)==before
    (WORK/'machine.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
