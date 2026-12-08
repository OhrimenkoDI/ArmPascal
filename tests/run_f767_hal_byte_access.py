"""Compare pinned HAL byte access wrappers against the native GOZ-Window BIN."""
import argparse
import hashlib
import json
import re
from pathlib import Path

from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
                     UC_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB)
from unicorn.arm_const import (UC_CPU_ARM_CORTEX_M7, UC_ARM_REG_LR, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_SP, UC_ARM_REG_XPSR)

import apc
from compat.fixes import prepare_fixed_sources
from compat.project import read_source
from run_goz_window_move_audit import FLASH_BASE,IMAGE_SHA256,RAM_BASE,RETURN


ROOT=Path(__file__).resolve().parents[1]
HAL=ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet/HAL_STM32F7xx.mpas'
WORK=ROOT/'build/f767-hal-byte-access'
ROUTINES={
    'EndianWord':(2,'endian',True,None),
    'EndianDWord':(4,'endian',True,None),
    'GetByte':(1,'get',False,0x08004E0C),
    'SetByte':(1,'set',False,0x08000C5C),
    'GetWord_':(2,'get',True,0x08004B70),
    'SetWord_':(2,'set',True,0x08001AB4),
    'GetDWord':(4,'get',False,0x080012D8),
    'SetDWord':(4,'set',False,0x080010B4),
    'GetDWord_':(4,'get',True,0x080010FC),
    'SetDWord_':(4,'set',True,0x080007E0),
}
PROBE="""program HALByteAccessProbe;
uses HALByteAccess;
var BufferA:array[16]of byte; B:byte; W:word; D:dword;
begin
  GetByte(@BufferA[0],B); SetByte(@BufferA[0],B);
  GetWord_(@BufferA[0],W); SetWord_(@BufferA[0],W); EndianWord(W);
  GetDWord(@BufferA[0],D); SetDWord(@BufferA[0],D);
  GetDWord_(@BufferA[0],D); SetDWord_(@BufferA[0],D); EndianDWord(D);
  while true do;
end.
"""


def patched_unit():
    original=read_source(HAL)[0]
    fixed,remaining,applied=prepare_fixed_sources([HAL],[original],('goz-window-hal-byte-access',))
    assert not remaining and len(applied)==1 and len(fixed[0])==len(original)
    headers=[]
    routines=[]
    implementation=original.lower().index('implementation')
    for name in ROUTINES:
        header=re.compile(r'^Procedure '+name+r'[^\r\n]*',re.I|re.M).search(original,implementation)
        assert header is not None
        begin=original.index('  asm',header.end())
        asm_end=original.index('  end;',begin)+len('  end;')
        stop=original.index(' end;',asm_end)+len(' end;')
        body=fixed[0][header.start():stop]
        assert ' asm' not in body.lower(),body
        headers.append(header[0])
        routines.append(body)
    return '\r\n'.join(['unit HALByteAccess;',*headers,'implementation',*routines,'end.','']),applied[0]


def execute(image,entry,width,operation,reverse,value,offset,alias):
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(FLASH_BASE,0x10000)
    cpu.mem_write(FLASH_BASE,image)
    cpu.mem_map(RAM_BASE,0x1000)
    cpu.mem_write(RAM_BASE,b'\xa5'*0x1000)
    src=RAM_BASE+0x100+offset
    dst=src if alias or operation!='get' else RAM_BASE+0x300+offset
    encoded=value.to_bytes(width,'little')
    if operation!='set':
        cpu.mem_write(src,encoded)
    for register,value in ((UC_ARM_REG_R0,src),
                           (UC_ARM_REG_R1,int.from_bytes(encoded,'little') if operation=='set' else dst),
                           (UC_ARM_REG_LR,RETURN|1),(UC_ARM_REG_SP,RAM_BASE+0xff0),(UC_ARM_REG_XPSR,1<<24)):
        cpu.reg_write(register,value)
    writes=[]
    returned=[]

    def code(current,address,_width,_user):
        if address==RETURN:
            returned.append(True)
            current.emu_stop()

    def memory(_cpu,access,address,amount,_value,_user):
        if RAM_BASE<=address<RAM_BASE+0x800:
            writes.append(('write' if access==UC_MEM_WRITE else 'read',address-RAM_BASE,amount))

    cpu.hook_add(UC_HOOK_CODE,code)
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory)
    cpu.emu_start(entry|1,0,count=100)
    expected=encoded[::-1] if reverse else encoded
    assert returned and bytes(cpu.mem_read(dst-1,width+2))==b'\xa5'+expected+b'\xa5',(operation,width,value,writes)
    reads=[] if operation=='set' else [('read',src-RAM_BASE,width)]
    assert writes==reads+[('write',dst-RAM_BASE,width)],(operation,width,value,writes)
    if operation=='get' and not alias:
        assert bytes(cpu.mem_read(src,width))==encoded
    return {'bufferHex':expected.hex(),'accesses':writes}


def cases(width,operation):
    for value in (0,1<<(width*8-1)|1,(1<<(width*8))-1,0xFEDCBA98&((1<<(width*8))-1)):
        for offset in (0,1,2,3):
            for alias in ((False,True) if operation=='get' else (False,)):
                yield value,offset,alias


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('native_bin',type=Path)
    args=parser.parse_args()
    native=args.native_bin.read_bytes()
    if hashlib.sha256(native).hexdigest()!=IMAGE_SHA256:
        raise ValueError('The supplied native BIN differs from the audited image')
    unit,fix=patched_unit()
    inputs=WORK/'inputs'
    inputs.mkdir(parents=True,exist_ok=True)
    source,adapter=inputs/'HALByteAccessProbe.mpas',inputs/'HALByteAccess.mpas'
    source.write_bytes(PROBE.replace('\n','\r\n').encode('ascii'))
    adapter.write_bytes(unit.encode('ascii'))
    result={'target':'STM32F767ZI','nativeImageSha256':IMAGE_SHA256,'sourceFix':fix,
            'hardwareTested':False,'native':{},'profiles':{}}
    for name,(width,operation,reverse,entry) in ROUTINES.items():
        if entry is not None:
            observed=[execute(native,entry,width,operation,reverse,*case) for case in cases(width,operation)]
            result['native'][name]={'entry':f'0x{entry:08X}','observations':len(observed),
                                    'unalignedPattern':observed[-1]}
    for profile in ('debug','release'):
        out=WORK/profile
        built=apc.build(source,[adapter],out,profile,target=result['target'])
        image=(out/(source.stem+'.bin')).read_bytes()
        symbols=[line.split() for line in (out/(source.stem+'.symbols.txt')).read_text().splitlines()]
        rows={}
        for name,(width,operation,reverse,_) in ROUTINES.items():
            prefix='HALBYTEACCESS_$$_'+name.upper()+'$'
            entry,=(int(fields[0],16) for fields in symbols if len(fields)==3 and fields[2].startswith(prefix))
            observed=[execute(image,entry,width,operation,reverse,*case) for case in cases(width,operation)]
            rows[name]={'entry':f'0x{entry:08X}','observations':len(observed),'unalignedPattern':observed[-1]}
        result['profiles'][profile]={'binSha256':built['sha256'],'routines':rows}
    (ROOT/'reports/f767-hal-byte-access-tests.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print('192 native and 224 per ARM profile HAL access observations passed')


if __name__=='__main__':
    main()
