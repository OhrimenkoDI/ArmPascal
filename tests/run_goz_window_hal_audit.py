"""Inventory the active HAL assembly and replay the handwritten FillChar."""
import argparse
import hashlib
import json
import struct
from pathlib import Path

from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE,
                     UC_MODE_MCLASS, UC_MODE_THUMB)
from unicorn.arm_const import (UC_CPU_ARM_CORTEX_M7, UC_ARM_REG_LR, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R5, UC_ARM_REG_XPSR)

from compat.device_flags import KNOWN_PREDEFINED,predefined_flags
from compat.fixes import prepare_fixed_sources
from compat.frontend import tokenize
from compat.includes import IncludeResolver
from compat.preprocessor import flags_from_pld,preprocess
from compat.project import build_inputs,read_source
from emulator_version import engine_info
from run_goz_window_move_audit import FLASH_BASE,IMAGE_SHA256,RAM_BASE,RETURN


ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window'
INCLUDES = ROOT/'legacy-snapshots/include-dependencies/2a0aa9370b00a96b'
LISTING = ROOT/'legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst'
FILL = 0x08003888
FILL_END = 0x080038C0


def inventory():
    sources,plds,_,meta=build_inputs(SNAPSHOT/'GOZWindow.mppar',include_dirs=[INCLUDES])
    flags=predefined_flags(meta['device'])
    for path in plds:
        flags.update(flags_from_pld(read_source(path)[0],str(path)))
    resolver=IncludeResolver({path.parent for path in sources},[INCLUDES])
    fixed,_,_=prepare_fixed_sources(sources,[read_source(path)[0] for path in sources],
                                   ('goz-window-ether-addresses','goz-window-move'))
    listing=read_source(LISTING)[0].splitlines()
    labels={line.strip()[:-1].lower() for line in listing if line.strip().endswith(':')}
    assembly=[]
    for path,text in zip(sources,fixed):
        source,_=preprocess(text,str(path),flags,include_loader=resolver,known_flags=KNOWN_PREDEFINED)
        tokens=[t for t in tokenize(source,str(path)) if t.kind not in ('space','comment')]
        routine=None
        for i,token in enumerate(tokens[:-1]):
            key=token.text.lower()
            if key in ('procedure','function') and tokens[i+1].kind=='id':
                routine=tokens[i+1].text
            if key=='asm':
                symbol=routine.lower() if routine else ''
                linked=('_'+symbol in labels or path.stem.lower()+'_'+symbol in labels)
                assembly.append({'module':path.name,'line':token.line,'routine':routine,
                                 'labelInNativeListing':linked})
    return {'modules':len(sources),'flags':sorted(flags),'remainingAssembly':assembly}


def fill(image,size):
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(FLASH_BASE,0x10000)
    cpu.mem_write(FLASH_BASE,image)
    cpu.mem_map(RAM_BASE,0x1000)
    cpu.mem_write(RAM_BASE,b'\xa5'*0x1000)
    destination=RAM_BASE+0x101
    for register,value in ((UC_ARM_REG_R0,destination),(UC_ARM_REG_R1,size),(UC_ARM_REG_R2,0xa7),
                           (UC_ARM_REG_LR,RETURN|1),(UC_ARM_REG_XPSR,1<<24)):
        cpu.reg_write(register,value)
    writes={}
    returned=[]

    def code(current,address,_width,_user):
        if address==RETURN:
            returned.append(True)
            current.emu_stop()
        else:
            assert FILL<=address<FILL_END,hex(address)

    def memory(_cpu,_access,address,width,_value,_user):
        assert address>=destination
        key='write'+str(width)
        writes[key]=writes.get(key,0)+1

    cpu.hook_add(UC_HOOK_CODE,code)
    cpu.hook_add(UC_HOOK_MEM_WRITE,memory)
    budget=64 if size==0 else 300
    cpu.emu_start(FILL|1,0,count=budget)
    actual_size=size if size else 20
    actual=cpu.mem_read(destination-1,actual_size+2)
    assert actual==b'\xa5'+b'\xa7'*actual_size+b'\xa5',actual.hex()
    return {'size':size,'returned':bool(returned),'instructionBudget':budget,'writes':writes,
            'remainingTail':f'0x{cpu.reg_read(UC_ARM_REG_R5):08X}','filledBytes':actual_size}


def barrier_sites(image):
    names={0x8f40:'DSB',0x8f50:'DMB',0x8f60:'ISB'}
    result={name:[] for name in names.values()}
    for i in range(0,len(image)-3,2):
        high,low=struct.unpack_from('<HH',image,i)
        if high==0xf3bf and low&0xfff0 in names:
            result[names[low&0xfff0]].append(f'0x{FLASH_BASE+i:08X}')
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bin',type=Path,help='The original GOZWindow.bin')
    options=parser.parse_args()
    image=options.bin.read_bytes()
    digest=hashlib.sha256(image).hexdigest()
    if digest!=IMAGE_SHA256:
        raise ValueError(f'Native GOZWindow.bin SHA-256 differs: {digest}')
    manifest=inventory()
    remaining=manifest['remainingAssembly']
    assert manifest['modules']==25 and len(remaining)==18
    assert {row['module'] for row in remaining}=={'HAL_STM32F7xx.mpas'}
    assert {row['routine'] for row in remaining if row['labelInNativeListing']}=={
        'GetByte','SetByte','GetWord_','SetWord_','GetDWord','SetDWord',
        'GetDWord_','SetDWord_','FillChar'}
    cases=[]
    for size,expected in ((0,{'write1':20}),(1,{'write1':1}),(15,{'write1':15}),
                          (16,{'write4':4}),(17,{'write4':4,'write1':1}),
                          (32,{'write4':8}),(36,{'write4':8,'write1':4})):
        row=fill(image,size)
        assert row['returned']==bool(size) and row['writes']==expected,row
        assert row['remainingTail']==('0x00000000' if size else '0xFFFFFFED'),row
        cases.append(row)
    barriers=barrier_sites(image)
    assert not any(barriers.values()),barriers
    report={'target':'STM32F767ZI','nativeImageSha256':digest,'hardwareTested':False,
            'emulator':engine_info(),'manifest':manifest,'barrierOpcodes':barriers,
            'fillCharEntry':f'0x{FILL:08X}','fillChar':cases}
    out=ROOT/'reports/goz-window-hal-audit-tests.json'
    out.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(len(remaining),'active assembly blocks and',len(cases),'native FillChar observations verified')


if __name__=='__main__':
    main()
