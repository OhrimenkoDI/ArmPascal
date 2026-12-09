"""Check actual generated GOZ-Window Ethernet HAL routines on simulated MMIO."""
import argparse
import itertools
import json
from pathlib import Path
import struct

from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
                     UC_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB)
from unicorn.arm_const import (UC_CPU_ARM_CORTEX_M7, UC_ARM_REG_LR, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_ARM_REG_SP, UC_ARM_REG_XPSR)

import apc
from compat import armbuild
from compat.corpus import sha
from compat.rtl import ensure_compact_rtl
from compat.targets import get_target
from run_goz_window_move_audit import IMAGE_SHA256


ROOT=apc.ROOT
WORK=ROOT/'build/f767-window-ether-machine'
TARGET=get_target('STM32F767ZI')
RETURN=0x0800FFF0
ETH=0x40028000
DAC=0x40007400
SCB_CCR=0xE000ED14
NVIC=0xE000E43C
HANDLE=0x20022000
DESCRIPTORS=0x20022400
BUFFERS=0x20023000
NATIVE={'rx':0x08005BFC,'tx':0x08005D78,'flag':0x08005E24,
        'mac':0x080019D4,'priority':0x080017B8}
SOURCE="""program GozEtherHALProbe;
{$mode objfpc}{$H-}
uses HAL_Ethernet, HAL_STM32F7xx, MikroNVICF767, MikroBitOpsF767;
var H:TETH_HandleTypeDef; D:TETH_DMADescTypeDef;
    B:TByteArray; P:LongWord;
begin
  P:=HAL_ETH_DMARxDescListInit(@H,@D,@B,1);
  P:=HAL_ETH_DMATxDescListInit(@H,@D,@B,1);
  P:=__HAL_ETH_DMA_GET_FLAG(@H,1);
  ETH_MACAddressConfig(@H,0,@B[0]);
  NVIC_SetIntPriority(IVT_INT_ETH,7);
  SetBit(P,31);
  ClearBit(P,0);
  DAC_Cmd(0,True);
  SCB_EnableICache;
  SCB_DisableICache;
  while true do;
end.
"""
ARM={'rx':'HAL_ETH_DMARXDESCLISTINIT','tx':'HAL_ETH_DMATXDESCLISTINIT',
     'flag':'__HAL_ETH_DMA_GET_FLAG','mac':'ETH_MACADDRESSCONFIG',
     'priority':'NVIC_SETINTPRIORITY','dac':'DAC_CMD','bit_set':'SETBIT','bit_clear':'CLEARBIT',
     'cache_on':'SCB_ENABLEICACHE','cache_off':'SCB_DISABLEICACHE'}


def run(image,entry,args,words=(),payload=None):
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for address,size in ((0x08000000,0x10000),(0x20020000,0x60000),
                         (ETH,0x2000),(DAC,0x100),(0xE000E000,0x1000)):
        # DAC_CR is not page-aligned.
        address &= ~0xfff
        cpu.mem_map(address,max(size,0x1000))
    cpu.mem_write(TARGET.flash_base,image)
    def write(address,value):
        cpu.mem_write(address,struct.pack('<I',value))
    def read(address):
        return struct.unpack('<I',cpu.mem_read(address,4))[0]
    write(HANDLE,ETH)
    for address,value in words:
        write(address,value)
    if payload is not None:
        cpu.mem_write(BUFFERS,payload)
    regs=(UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)
    for register,value in ((UC_ARM_REG_LR,RETURN|1),(UC_ARM_REG_SP,0x2007FFF0),
                           (UC_ARM_REG_XPSR,1<<24),*zip(regs,args)):
        cpu.reg_write(register,value)

    events=[]
    def memory(core,access,address,width,value,_user):
        assert width==4,(address,width)
        events.append(('write' if access==UC_MEM_WRITE else 'read',address,
                       value if access==UC_MEM_WRITE else read(address)))
    def code(core,address,width,_user):
        if width==4:
            op=bytes(core.mem_read(address,4))
            if op==b'\xBF\xF3\x4F\x8F':
                events.append(('dsb',))
            elif op==b'\xBF\xF3\x6F\x8F':
                events.append(('isb',))
    for base,size in ((ETH,0x2000),(0x40007000,0x1000),(0xE000E000,0x1000)):
        cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory,begin=base,end=base+size-1)
    cpu.hook_add(UC_HOOK_CODE,code)
    cpu.emu_start(entry|1,RETURN,count=12000)
    descriptors=[tuple(read(DESCRIPTORS+32*i+4*j) for j in range(8)) for i in range(4)]
    return cpu.reg_read(UC_ARM_REG_R0),events,descriptors


def engine_checks(image,entries,*,native=False):
    results={}
    for direction,count,setting in itertools.product(('rx','tx'),(1,2,4),(0,1)):
        args=(HANDLE,DESCRIPTORS,BUFFERS,count)
        # Init.RxMode and Init.ChecksumMode are 32-bit words in the pinned record.
        words=((HANDLE+24,setting),(HANDLE+28,setting))
        status,trace,rows=run(image,entries[direction],args,words)
        assert trace==[('write',ETH+(0x100C if direction=='rx' else 0x1010),DESCRIPTORS)],trace
        assert status==0,(direction,count,setting,status)
        for i,row in enumerate(rows):
            if i>=count:
                assert row==(0,)*8
                continue
            assert row[2:4]==(BUFFERS+i*1524,DESCRIPTORS+((i+1)%count)*32),(direction,count,setting,row)
        results[f'{direction}-{count}-{setting}']={'mmio':trace,'descriptors':rows}
    for flags,mask in ((0,1),(0x10001,1),(0x10001,0x10001),(0x10001,3),(0,0)):
        value,trace,_=run(image,entries['flag'],(HANDLE,mask),((ETH+0x1014,flags),))
        assert trace==[('read',ETH+0x1014,flags)]
        assert value==(0xFFFFFFFF if flags&mask==mask else 0),(flags,mask,value)
        results[f'flag-{flags}-{mask}']=value
    for offset in (0,8,16,24):
        _,trace,_=run(image,entries['mac'],(HANDLE,offset,BUFFERS),payload=bytes.fromhex('0ead0a11030f'))
        assert trace==[('write',ETH+0x40+offset,0x0F03),('write',ETH+0x44+offset,0x110AAD0E)],trace
        results[f'mac-{offset}']=trace
    for priority,seed in itertools.product((0,7,15),(0,0xABCDEF12)):
        _,trace,_=run(image,entries['priority'],(77,priority),((NVIC,seed),))
        final=(seed&~0xF000)|(priority<<12)
        expected=[('read',NVIC,seed),('write',NVIC,final)]
        if native:
            middle=seed&~0xF000
            expected=[('read',NVIC,seed),('write',NVIC,middle),('read',NVIC,middle),('write',NVIC,final)]
        assert trace==expected,trace
        results[f'priority-{priority}-{seed}']=final
    return results


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('native_bin',type=Path)
    parser.add_argument('generated',type=Path)
    args=parser.parse_args()
    assert sha(args.native_bin)==IMAGE_SHA256
    generated=args.generated.resolve()
    reference=engine_checks(args.native_bin.read_bytes(),NATIVE,native=True)
    WORK.mkdir(parents=True,exist_ok=True)
    source=WORK/'GozEtherHALProbe.pp'
    source.write_bytes(SOURCE.replace('\n','\r\n').encode('ascii'))
    backend=apc.backend()
    rtl=ensure_compact_rtl(backend,TARGET.arch,TARGET.hardware_fpu)
    result={'target':TARGET.name,'hardwareUsed':False,'nativeSha256':IMAGE_SHA256,
            'nativeCases':len(reference),'nativeResults':reference,'profiles':{}}
    for profile in ('debug','release'):
        out=WORK/profile
        cfg={'root':ROOT,'name':source.stem,'source':source,'output':out,
             'compiler':ROOT/'fpc-arm/source/compiler/ppcrossarm.exe','rtl':rtl,'board':ROOT/'fpc-arm/board',
             'unitPaths':[generated,generated.parent,ROOT/'compat/runtime'],
             'target':TARGET.name,'fpu':TARGET.hardware_fpu}
        armbuild.build(cfg,profile,backend)
        image=(out/(source.stem+'.bin')).read_bytes()
        symbols={p[2]:int(p[0],16) for line in (out/(source.stem+'.symbols.txt')).read_text().splitlines()
                 if len(p:=line.split())==3}
        entries={}
        for key,name in ARM.items():
            entries[key],=(value for symbol,value in symbols.items()
                           if symbol.split('_$$_')[-1].split('$')[0]==name)
        assert engine_checks(image,entries)==reference
        for enabled,channel,seed in itertools.product((False,True),(0,16),(0,0xABCDEF12)):
            _,trace,_=run(image,entries['dac'],(channel,int(enabled)),((DAC,seed),))
            mask=1<<channel
            assert trace==[('read',DAC,seed),('write',DAC,(seed|mask) if enabled else (seed&~mask))],trace
        for seed in (0,0x00040208,0xABCD1234):
            _,trace,_=run(image,entries['cache_on'],(),((SCB_CCR,seed),))
            assert trace==[('dsb',),('isb',),('write',0xE000EF50,0),('dsb',),('isb',),
                           ('read',SCB_CCR,seed),('write',SCB_CCR,seed|0x20000),('dsb',),('isb',)],trace
            _,trace,_=run(image,entries['cache_off'],(),((SCB_CCR,seed),))
            assert trace==[('dsb',),('isb',),('read',SCB_CCR,seed),('write',SCB_CCR,seed&~0x20000),
                           ('write',0xE000EF50,0),('dsb',),('isb',)],trace
        for operation,bit,seed in itertools.product(('bit_set','bit_clear'),(0,7,31,32,0xffffffff),(0,0xF23400FF)):
            _,trace,_=run(image,entries[operation],(DAC,bit),((DAC,seed),))
            if bit<=31:
                mask=1<<bit
                value=(seed|mask) if operation=='bit_set' else (seed&~mask)
                assert trace==[('read',DAC,seed),('write',DAC,value)],trace
            else:
                assert trace==[],trace
        result['profiles'][profile]={'nativeCases':len(reference),'dacAndCacheCases':14,'bitCases':20,
                                     'sha256':sha(out/(source.stem+'.bin')),
                                     'disasmSha256':sha(out/(source.stem+'.disasm.txt'))}
        print(profile,result['profiles'][profile],flush=True)
    (WORK/'machine.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
