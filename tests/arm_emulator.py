"""Core execution with the selected Unicorn CPU and exact target RAM/Flash bounds."""
from pathlib import Path
import struct
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tmp/testdeps'))
from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE,
                     UC_HOOK_MEM_WRITE, UC_HOOK_MEM_READ, UC_MEM_READ, UC_PROT_READ, UC_PROT_EXEC)
from unicorn.arm_const import (UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_ARM_REG_PC,
    UC_CPU_ARM_CORTEX_M0, UC_CPU_ARM_CORTEX_M3, UC_CPU_ARM_CORTEX_M4, UC_CPU_ARM_CORTEX_M7)


def execute_target(out,name,count,marker,target,*,halt=False,inspect_dtcm=False,instruction_limit=2_000_000):
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    model={'cortex-m0plus':UC_CPU_ARM_CORTEX_M0,
           'cortex-m3':UC_CPU_ARM_CORTEX_M3,'cortex-m4':UC_CPU_ARM_CORTEX_M4,'cortex-m7':UC_CPU_ARM_CORTEX_M7}[target.cpu]
    cpu.ctl_set_cpu_model(model)
    cpu.mem_map(target.flash_base,target.flash_bytes)
    cpu.mem_map(target.ram_base,target.ram_bytes)
    # These are mock register cells, not emulated STM32 peripheral devices.
    cpu.mem_map(0x40020000,0x2000)
    cpu.mem_map(0xE000E000,0x2000)
    cpu.mem_write(target.ram_base,b'\xa5'*target.ram_bytes)
    if inspect_dtcm:
        from compat.absolute_ram import WINDOW_START, WINDOW_END
        cpu.mem_map(0x20000000,0x20000)
        cpu.mem_write(WINDOW_START-4,b'\xa5'*(WINDOW_END-WINDOW_START+8))
    data=(out/(name+'.bin')).read_bytes()
    cpu.mem_write(target.flash_base,data)
    cpu.mem_protect(target.flash_base,target.flash_bytes,UC_PROT_READ|UC_PROT_EXEC)
    symbols={p[2]:int(p[0],16) for line in (out/(name+'.symbols.txt')).read_text().splitlines() if len(p:=line.split())==3}
    address=next(v for k,v in symbols.items() if k.endswith('_$$_RESULTS'))
    sp,reset=struct.unpack('<II',data[:8])
    cpu.reg_write(UC_ARM_REG_SP,sp)
    cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    done=[];stats={'executedInstructions':0,'mmio':[],'minimumSp':sp,
                   'note':'Counts include startup, not a speed benchmark; MMIO cells are mocked.'}
    dtcm_writes=[]
    def code(uc,pc,size,user):
        stats['executedInstructions']+=1
        stats['minimumSp']=min(stats['minimumSp'],uc.reg_read(UC_ARM_REG_SP))
    def memory(uc,access,addr,size,value,user):
        if access!=UC_MEM_READ and addr==address+count*4 and value==marker:
            done.append(True);uc.emu_stop()
        if inspect_dtcm and access!=UC_MEM_READ and WINDOW_START-4<=addr<WINDOW_END+4:
            dtcm_writes.append((addr,size,value))
        if 0x40020000<=addr<0x40021000:
            stats['mmio'].append({'operation':'read' if access==UC_MEM_READ else 'write',
                                  'address':addr,'bytes':size,'value':value if access!=UC_MEM_READ else None})
    cpu.hook_add(UC_HOOK_CODE,code)
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory)
    stop=symbols['_haltproc'] if halt else 0
    try:
        cpu.emu_start(reset,stop,count=instruction_limit)
    except Exception as exc:
        pc=cpu.reg_read(UC_ARM_REG_PC)
        nearby=sorted(((v,k) for k,v in symbols.items() if v<=pc),reverse=True)[:3]
        raise RuntimeError(f'{target.name}/{name}: {exc}; PC={pc:#x}; nearby={nearby}') from exc
    if halt:
        assert not done and cpu.reg_read(UC_ARM_REG_PC)==stop
    else:assert done,(name,target.name,'did not complete')
    stats['observedStackBytes']=sp-stats.pop('minimumSp')
    stats['cpuModel']=target.cpu if target.cpu!='cortex-m0plus' else 'cortex-m0 (ARMv6-M instruction model)'
    if inspect_dtcm:
        stats['dtcmWrites']=dtcm_writes
        stats['dtcmWithGuards']=bytes(cpu.mem_read(WINDOW_START-4,WINDOW_END-WINDOW_START+8)).hex()
    values=list(struct.unpack('<'+str(count)+'I',cpu.mem_read(address,count*4)))
    return values,stats
