"""Execute actual ARM NVIC library code; MMIO traces modeled, no IRQ delivery."""
import json,struct,hashlib
from pathlib import Path
import apc
from compat.targets import get_target
from compat.interrupts import vector_table
from emulator_version import engine_info
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS,UC_HOOK_CODE,UC_HOOK_MEM_READ,UC_HOOK_MEM_WRITE,UC_MEM_READ,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import UC_CPU_ARM_CORTEX_M4,UC_CPU_ARM_CORTEX_M7,UC_ARM_REG_SP,UC_ARM_REG_XPSR,UC_ARM_REG_PC

ROOT=apc.ROOT;WORK=ROOT/'build/nvic-tests';MARKER=0x600D0086
VALID={r['vectorIndex'] for r in vector_table('STM32F401CC') if r['vectorIndex']>=16 and r['stHandler']!='0'}
INPUTS=list(range(102))+[255,256,65535,65536,0xFFFFFFFF]
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()

def write(path,text):
    path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(text.replace('\n','\r\n').encode('ascii'));return path

def prepare(form, work=WORK):
    declarations='var Results:array[0..0]of dword;InputVector,InputEnable:dword;\n'
    body='procedure RunProbe;begin if InputEnable=1 then NVIC_IntEnable(InputVector) else NVIC_IntDisable(InputVector);Results[0]:=$600D0086;end;\n'
    if form=='program':
        return write(work/'input/program/NVICProbe.mpas','program NVICProbe;'+declarations+body+'begin RunProbe;while true do;end.'),[]
    unit=write(work/'input/unit/NVICBody.mpas','unit NVICBody;'+declarations+'procedure RunProbe;implementation\n'+body+'end.')
    return write(work/'input/unit/NVICProbe.mpas','program NVICProbe;uses NVICBody;begin RunProbe;while true do;end.'),[unit]

def observe(out,target,vector,enable,mutation=None,*,valid=VALID):
    data=bytearray((out/'NVICProbe.bin').read_bytes())
    symbols={p[2]:int(p[0],16) for line in (out/'NVICProbe.symbols.txt').read_text().splitlines() if len(p:=line.split())==3}
    def symbol(part):
        matches=[v for k,v in symbols.items() if part in k];assert len(matches)==1,(part,matches);return matches[0]
    run=symbol('_$$_RUNPROBE');result=symbol('_$$_RESULTS');iv=symbol('_$$_INPUTVECTOR');en=symbol('_$$_INPUTENABLE')
    if mutation:
        address=symbol('MIKRONVICF401_$$_STOREREGISTER')-target.flash_base
        assert data[address:address+2]==b'\x01\x60'
        data[address:address+2]={'width':b'\x01\x80','address':b'\x41\x60','read':b'\x01\x68'}[mutation]
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7 if target.cpu=='cortex-m7' else UC_CPU_ARM_CORTEX_M4)
    cpu.mem_map(target.flash_base,target.flash_bytes);cpu.mem_write(target.flash_base,bytes(data))
    cpu.mem_protect(target.flash_base,target.flash_bytes,UC_PROT_READ|UC_PROT_EXEC)
    cpu.mem_map(target.ram_base,target.ram_bytes);cpu.mem_map(0xE000E000,0x2000)
    sp,entry=struct.unpack_from('<II',data);cpu.reg_write(UC_ARM_REG_SP,sp);cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    if target.name == 'STM32H743VI':
        # The H743 startup clears the entire AXI SRAM in doubleword stores.
        main = symbols['PASCALMAIN']
        cpu.emu_start(entry, main, count=400000)
        assert cpu.reg_read(UC_ARM_REG_PC) == main, 'Reset did not reach PASCALMAIN'
        entry = main | 1
    traces=[];instructions=[];memory_positions=[];started=[];done=[];stopped=[]
    def code(uc,pc,size,user):
        if pc==run:
            started.append(True);uc.mem_write(iv,struct.pack('<I',vector));uc.mem_write(en,struct.pack('<I',enable))
        if started:instructions.append(bytes(uc.mem_read(pc,size)).hex())
        if pc==symbols['_haltproc']:stopped.append(True);uc.emu_stop()
    def memory(uc,access,address,size,value,user):
        if started and 0xE000E000<=address<0xE0010000:
            traces.append({'read':access==UC_MEM_READ,'address':address,'bytes':size,'value':value if access!=UC_MEM_READ else None})
            memory_positions.append(len(instructions)-1)
        if access!=UC_MEM_READ and address==result and value==MARKER:done.append(True);uc.emu_stop()
    cpu.hook_add(UC_HOOK_CODE,code);cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory)
    cpu.emu_start(entry,0,count=100000)
    assert len(started)==1
    if vector in valid:
        irq=vector-16;expected=[{'read':False,'address':(0xE000E100 if enable else 0xE000E180)+(irq//32)*4,'bytes':4,'value':1<<(irq%32)}]
        assert traces==expected,(vector,enable,traces,expected)
        assert done and not stopped
        if not enable:
            assert 'bff34f8f' in instructions and 'bff36f8f' in instructions,'Missing DSB/ISB'
            assert memory_positions[0]<instructions.index('bff34f8f')<instructions.index('bff36f8f')
    else:assert stopped and not done and not traces,('Invalid vector touched MMIO or returned',vector,traces)
    return {'vector':vector,'enable':bool(enable),'outcome':'write-one' if vector in valid else 'halt-before-MMIO','mmio':traces}

def main():
    tracked=['tests/run_nvic.py','tests/test_nvic.py','libraries/stm32/MikroNVICF401.pas','compat/libraries.py','compat/interrupts.py','compat/data/f401-vectors.json','compat/frontend.py','compat/armbuild.py','apc.py']
    report={'status':'running','hardwareTested':False,'scope':'Actual ARM instructions; exact NVIC store addresses/widths/masks and disable barriers. No emulated NVIC delivery or peripheral timing claim.',
        'emulator':engine_info(),'sourceHashes':{p:sha(ROOT/p) for p in tracked},'fpcSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),'images':[],'negativeControls':[]}
    output=ROOT/'reports/nvic-tests.json'
    try:
        for name in ('STM32F401CC','STM32F401RC','STM32F401RE'):
            for form in ('program','unit'):
                source,units=prepare(form)
                for profile in ('debug','release'):
                    out=WORK/name/form/profile;built=apc.build(source,units,out,profile,target=name,libraries=['nvic-f401'])
                    assert (out/'generated/MikroNVICF401.pas').read_bytes()==(ROOT/'libraries/stm32/MikroNVICF401.pas').read_bytes()
                    rows=[observe(out,get_target(name),v,e) for v in INPUTS for e in (0,1)]
                    report['images'].append({'target':name,'form':form,'profile':profile,'binSha256':built['sha256'],'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'cases':rows})
                    print(name,form,profile,len(rows),'NVIC cases passed',flush=True)
        for mutation in ('width','address','read'):
            try:observe(out,get_target(name),44,1,mutation)
            except AssertionError as exc:
                assert len(exc.args)==1 and isinstance(exc.args[0],tuple) and exc.args[0][:2]==(44,1),('Mutation failed before MMIO verification',mutation,exc.args)
                report['negativeControls'].append(mutation)
            else:raise AssertionError('Observer accepted corrupted store: '+mutation)
        report['summary']={'images':len(report['images']),'cases':sum(len(r['cases']) for r in report['images']),'validExternalVectors':len(VALID),'invalidInputs':len(set(INPUTS)-VALID),'negativeControls':len(report['negativeControls'])}
        report['status']='passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:output.write_bytes((json.dumps(report,indent=2)+'\n').encode())

if __name__=='__main__':main()
