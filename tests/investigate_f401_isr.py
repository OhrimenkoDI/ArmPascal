"""F401 ISR ABI research: real handler code, explicitly host-modeled stacking.

This explicit harness bypasses production IV/ICS lowering and NVIC delivery. Unicorn
signals EXC_RETURN through hook 8; the observer checks and models unstacking.
"""
import hashlib,json,struct
from pathlib import Path
from unittest.mock import patch
import compare_targets as native
from compat.targets import get_target
from compat import armbuild
from compat.rtl import ensure_compact_rtl
from emulator_version import engine_info
import apc
from unicorn import *
from unicorn.arm_const import *

ROOT=native.ROOT
WORK=ROOT/'build/f401-isr-investigation'
REGS=[UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,
      UC_ARM_REG_R4,UC_ARM_REG_R5,UC_ARM_REG_R6,UC_ARM_REG_R7,
      UC_ARM_REG_R8,UC_ARM_REG_R9,UC_ARM_REG_R10,UC_ARM_REG_R11,UC_ARM_REG_R12]
VECTOR_NAMES={15:'SysTick',44:'TIM2',45:'TIM3'}
NAMES={15:'TickHandler',44:'OuterHandler',45:'InnerHandler'}


def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def oracle(seed):
    pad=[seed+i*3 for i in range(16)]
    pad[7]^=0x55aa
    return sum((value*(i+1))&0xffffffff for i,value in enumerate(pad))&0xffffffff


def inputs(fpc,unit):
    folder=WORK/'inputs'/('fpc' if fpc else 'native')/('unit' if unit else 'program')
    folder.mkdir(parents=True,exist_ok=True)
    header='unit IRQBody;\n' if unit else 'program IRQProbe;\n'
    if fpc:header+='{$mode objfpc}{$H-}\n'
    if unit and fpc:header+='interface\n'
    if fpc:header+='type dword=longword;\n'
    header+='var Seed,CountA,CountB,CountT,ValueA,ValueB,ValueT:dword;\n'
    if unit:header+='implementation\n'
    body='''procedure Touch(var Value:dword);
begin Value:=Value xor $55AA;end;
function Compute(NumberValue:dword):dword;
var Pad:array[0..15]of dword;I:word;Total:dword;
begin
  for I:=0 to 15 do Pad[I]:=NumberValue+I*3;
  Touch(Pad[7]);Total:=0;
  for I:=0 to 15 do Total:=Total+Pad[I]*(I+1);
  result:=Total;
end;
'''
    for vector in (44,45,15):
        name=NAMES[vector];suffix={44:'A',45:'B',15:'T'}[vector]
        mode=f"public name 'APC_ISR_{vector}';" if fpc else f'iv IVT_INT_{VECTOR_NAMES[vector]}; ics ICS_AUTO;'
        body+=f'procedure {name}; {mode}\n'
        body+=f'begin Inc(Count{suffix});\n'
        body+=f'  if Seed=0 then begin Value{suffix}:=$ABC000+{vector};exit;end;\n'
        body+=f'  Value{suffix}:=Compute(Seed+{vector})+{vector};\nend;\n'
    if unit:
        source=folder/('IRQBody'+('.pas' if fpc else '.mpas'))
        source.write_bytes((header+body+'end.\n').replace('\n','\r\n').encode('ascii'))
        main=folder/('IRQProbe'+('.pas' if fpc else '.mpas'))
        main.write_bytes(('program IRQProbe;\n'+('{$mode objfpc}\n' if fpc else '')+'uses IRQBody;\nbegin while true do;end.\n').replace('\n','\r\n').encode('ascii'))
        return main,[source]
    main=folder/('IRQProbe'+('.pas' if fpc else '.mpas'))
    main.write_bytes((header+body+'begin while true do;end.\n').replace('\n','\r\n').encode('ascii'))
    return main,[]


def source_slots(target):
    from audit_f401_vectors import st_vectors
    manifest=json.loads((ROOT/'tests/reference/f401-vector-sources.json').read_text())
    kind='xe' if target.name.endswith('RE') else 'xc'
    name='startup_stm32f401'+kind+'.s';p=ROOT/'build/f401-irq-audit'/name
    assert sha(p)==manifest['sources'][name]['sha256']
    return st_vectors(p.read_text()),manifest['sources'][name]


def research_board(target,original):
    """Explicit alternative test startup; not a change to the shipped backend."""
    startup,unit=original(target)
    slots,_=source_slots(target)
    values=['_stack_top','_START']+[
        ('APC_ENTRY_'+str(i)) if i in NAMES else ('0' if symbol=='0' else 'Default_Handler')
        for i,symbol in enumerate(slots[2:],2)]
    table='.syntax unified\n.cpu cortex-m4\n.thumb\n.section .init.interrupt_vectors,"a",%progbits\n.balign 4\n.global g_vectors\ng_vectors:\n'
    table+=''.join('  .word '+name+'\n' for name in values)
    startup=table+'.section .text.startup'+startup.split('.section .text.startup',1)[1]
    for vector in NAMES:
        # Preserve the interrupted r4 and EXC_RETURN; establish 8-byte SP alignment
        # even if CCR.STKALIGN was disabled and handler entry SP is only 4-aligned.
        startup+=f'''
.section .text.apc_entry_{vector},"ax",%progbits
.global APC_ENTRY_{vector}
.type APC_ENTRY_{vector},%function
.thumb_func
APC_ENTRY_{vector}:
  push {{r4,lr}}
  mov r4,sp
  bic r0,r4,#7
  mov sp,r0
  bl APC_ISR_{vector}
  mov sp,r4
  pop {{r4,pc}}
.size APC_ENTRY_{vector},.-APC_ENTRY_{vector}
'''
    return startup,unit


def build_fpc(target,profile,unit):
    source,units=inputs(True,unit)
    backend=apc.backend()
    rtl=ensure_compact_rtl(backend,target.arch)
    out=WORK/target.name/('unit-' if unit else '')/profile
    cfg={'root':ROOT,'name':'IRQProbe','source':source,'output':out,
         'compiler':ROOT/'fpc-arm/source/compiler/ppcrossarm.exe','rtl':rtl,
         'board':ROOT/'fpc-arm/board','unitPaths':[source.parent], 'target':target.name}
    original=armbuild.board_sources
    with backend.project_lock(out),patch.object(armbuild,'board_sources',lambda t:research_board(t,original)):
        built=armbuild.build(cfg,profile,backend)
    built['probeInputs']={str(p.relative_to(ROOT)):sha(p) for p in [source,*units,out/'core-board/startup.s']}
    return out,built


def load_symbols(out,built,fpc):
    if fpc:
        symbols={p[2]:int(p[0],16) for line in (out/'IRQProbe.symbols.txt').read_text().splitlines() if len(p:=line.split())==3}
        def find(name):
            if name in symbols:return symbols[name]
            matches=[v for k,v in symbols.items() if k.endswith('_$$_'+name.upper()) or ('_$$_'+name.upper()+'$') in k]
            assert len(matches)==1,(name,matches)
            return matches[0]
    else:
        def find(name):
            matches=[s['address'] for s in built['symbols'] if s['name']=='_'+name or s['name'].endswith('_'+name)]
            assert len(matches)==1,(name,matches)
            return matches[0]
    return find


def observe(out,built,target,compiler,fpc,seed,vector,process_stack,offset,align,nested,mutation=None):
    config=native.machine(target,None if fpc else compiler)
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
    for base,size in config['regions']:cpu.mem_map(base,size)
    for base,size in config['ramRegions']:cpu.mem_write(base,bytes(size))
    image=(out/'IRQProbe.bin').read_bytes();cpu.mem_write(config['flashBase'],image)
    cpu.mem_protect(config['flashBase'],(len(image)+4095)//4096*4096,UC_PROT_READ|UC_PROT_EXEC)
    find=load_symbols(out,built,fpc)
    slots,_=source_slots(target)
    for i in NAMES:
        value=struct.unpack_from('<I',image,i*4)[0]
        expected=find('APC_ENTRY_'+str(i) if fpc else NAMES[i])|1
        assert value==expected,('Vector mismatch',i,hex(value),hex(expected))
        if fpc:
            start=(value&~1)-config['flashBase']
            assert image[start:start+10]==bytes.fromhex('10b56c4624f007008546')
            assert image[start+14:start+18]==bytes.fromhex('a54610bd')
    if fpc:
        for i,symbol in enumerate(slots[2:],2):
            if symbol=='0':assert struct.unpack_from('<I',image,i*4)[0]==0
    cpu.mem_write(find('Seed'),struct.pack('<I',seed))
    reg_values=[0x12340000+(i+1)*0x101 for i in range(13)]
    for reg,value in zip(REGS,reg_values):cpu.reg_write(reg,value)
    initial_msp=target.stack_top-0x100-offset
    initial_psp=target.stack_top-0x1000-offset
    cpu.reg_write(UC_ARM_REG_MSP,initial_msp);cpu.reg_write(UC_ARM_REG_PSP,initial_psp)
    cpu.reg_write(UC_ARM_REG_CONTROL,2 if process_stack else 0)
    cpu.reg_write(UC_ARM_REG_XPSR,0xA1000000)
    cpu.reg_write(UC_ARM_REG_LR,0x08000F01)
    cpu.reg_write(UC_ARM_REG_PC,config['flashBase']+0x201)
    state={'event':None,'nested':False,'instructions':0,'calls':[], 'minimumMsp':initial_msp,
           'unalignedAccesses':0,'returns':[]}
    frames=[]
    def snapshot():
        return {'regs':[cpu.reg_read(r) for r in REGS],
            **{name:cpu.reg_read(reg) for name,reg in [('sp',UC_ARM_REG_SP),('msp',UC_ARM_REG_MSP),
               ('psp',UC_ARM_REG_PSP),('lr',UC_ARM_REG_LR),('pc',UC_ARM_REG_PC),
               ('xpsr',UC_ARM_REG_XPSR),('control',UC_ARM_REG_CONTROL),
               ('primask',UC_ARM_REG_PRIMASK),('basepri',UC_ARM_REG_BASEPRI),('faultmask',UC_ARM_REG_FAULTMASK)]}}
    original=snapshot()
    def enter(index):
        saved=snapshot();ipsr=saved['xpsr']&0x1ff
        psp=not ipsr and bool(saved['control']&2)
        stack=saved['psp' if psp else 'msp']
        padding=4 if align and stack%8 else 0
        frame_sp=stack-32-padding
        xpsr=saved['xpsr'] | (0x200 if padding else 0)
        values=[*saved['regs'][:4],saved['regs'][12],saved['lr'],saved['pc'],xpsr]
        raw=struct.pack('<8I',*values)
        cpu.mem_write(frame_sp,raw)
        if padding:cpu.mem_write(frame_sp+32,b'PAD!')
        exc=0xfffffff1 if ipsr else (0xfffffffd if psp else 0xfffffff9)
        cpu.reg_write(UC_ARM_REG_PSP if psp else UC_ARM_REG_MSP,frame_sp)
        cpu.reg_write(UC_ARM_REG_XPSR,0x01000000|index)
        cpu.reg_write(UC_ARM_REG_LR,exc)
        pc=struct.unpack_from('<I',image,index*4)[0]
        cpu.reg_write(UC_ARM_REG_PC,pc)
        frames.append({'saved':saved,'sp':frame_sp,'entryMsp':cpu.reg_read(UC_ARM_REG_MSP),
            'raw':raw,'padding':padding,'exc':exc,'vector':index,'psp':psp})
    def returned():
        frame=frames.pop();saved=frame['saved'];actual=snapshot()
        if mutation=='callee-register':actual['regs'][4]^=1
        if mutation=='stack-pointer':actual['msp']+=4
        if mutation=='exc-return':actual['pc']=0
        assert actual['regs'][4:12]==saved['regs'][4:12],('Callee registers damaged',frame['vector'],actual['regs'][4:12],saved['regs'][4:12])
        assert actual['msp']==frame['entryMsp'],('Handler MSP not restored',actual['msp'],frame['entryMsp'])
        raw=bytes(cpu.mem_read(frame['sp'],32))
        if mutation=='hardware-frame':raw=bytes([raw[0]^1])+raw[1:]
        assert raw==frame['raw'],'Hardware frame damaged'
        if frame['padding']:assert bytes(cpu.mem_read(frame['sp']+32,4))==b'PAD!'
        assert actual['pc']|1==frame['exc'],('Invalid EXC_RETURN',hex(actual['pc']),hex(frame['exc']))
        for name in ('control','primask','basepri','faultmask'):
            assert actual[name]==saved[name],('Special register changed',name,actual[name],saved[name])
        # Unicorn does NOT unstack; explicit independent host model begins here.
        values=struct.unpack('<8I',raw)
        for reg,value in zip(REGS[:4],values[:4]):cpu.reg_write(reg,value)
        cpu.reg_write(REGS[12],values[4]);cpu.reg_write(UC_ARM_REG_LR,values[5])
        cpu.reg_write(UC_ARM_REG_XPSR,values[7]&~0x200)
        cpu.reg_write(UC_ARM_REG_CONTROL,saved['control'])
        cpu.reg_write(UC_ARM_REG_MSP,saved['msp']);cpu.reg_write(UC_ARM_REG_PSP,saved['psp'])
        cpu.reg_write(UC_ARM_REG_PC,values[6]|1)
        assert snapshot()==saved,('Restored context mismatch',snapshot(),saved)
        state['returns'].append({'vector':frame['vector'],'excReturn':hex(frame['exc']),
            'frameAddress':frame['sp'],'paddingBytes':frame['padding'],'calleeRegistersPreserved':True,
            'hardwareFrameUnchanged':True,'unstacking':'explicit host model, not Unicorn/hardware'})
    compute=find('Compute');touch=find('Touch')
    body_entries={find('APC_ISR_'+str(v)):v for v in NAMES} if fpc else {}
    def code(uc,address,size,user):
        # Stop before the instruction executes; count it only after resuming.
        if address==touch and nested and not state['nested']:
            state['nested']=True;state['event']='nest';uc.emu_stop();return
        state['instructions']+=1
        state['minimumMsp']=min(state['minimumMsp'],uc.reg_read(UC_ARM_REG_MSP))
        if address in (compute,touch):
            sp=uc.reg_read(UC_ARM_REG_SP)
            state['calls'].append({'function':'Compute' if address==compute else 'Touch','spModulo8':sp%8})
            assert sp%4==0,('Internal call stack not word aligned',hex(address),hex(sp))
        if address in body_entries:
            sp=uc.reg_read(UC_ARM_REG_SP)
            state['calls'].append({'function':'ISR body '+str(body_entries[address]),'spModulo8':sp%8})
            assert sp%8==0,('Wrapper did not align body entry',hex(address),hex(sp))
    def intr(uc,number,user):
        assert number==8,('Unexpected CPU exception',number,hex(uc.reg_read(UC_ARM_REG_PC)))
        state['event']='return';uc.emu_stop()
    def memory(uc,access,address,size,value,user):
        if size in (2,4,8) and address%min(size,4):state['unalignedAccesses']+=1
    cpu.hook_add(UC_HOOK_CODE,code)
    cpu.hook_add(UC_HOOK_INTR,intr)
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory)
    enter(vector)
    while frames:
        state['event']=None
        cpu.emu_start(cpu.reg_read(UC_ARM_REG_PC)|1,0,count=200000)
        if state['event']=='nest':enter(45)
        elif state['event']=='return':returned()
        else:raise AssertionError(('Handler did not return',state))
    assert snapshot()==original
    assert state['unalignedAccesses']==0
    assert state['nested']==(nested and seed!=0)
    expected={name:0 for name in ('CountA','CountB','CountT','ValueA','ValueB','ValueT')}
    invoked=[vector]+([45] if state['nested'] else [])
    for index in invoked:
        suffix={44:'A',45:'B',15:'T'}[index]
        expected['Count'+suffix]+=1
        expected['Value'+suffix]=0xabc000+index if seed==0 else (oracle(seed+index)+index)&0xffffffff
    actual={name:struct.unpack('<I',cpu.mem_read(find(name),4))[0] for name in expected}
    assert actual==expected,(target.name,fpc,seed,actual,expected)
    return {'seed':seed,'vector':vector,'threadStack':'PSP' if process_stack else 'MSP',
        'preEntryOffset':offset,'modeledStkAlign':align,'nestedRequested':nested,
        'nestedAt':'Touch entry, outer Compute local array already initialized' if state['nested'] else None,
        'values':actual,'execution':state,'interruptedContextRestoredByModel':True}


def main():
    report={'status':'running','hardwareTested':False,'productionLowering':False,
        'scope':'Explicit FPC source and test-only startup wrappers; native iv/ics reference. Real ARM handler bodies and EXC_RETURN instructions, but exception entry/unstacking are modeled by the host. No NVIC delivery, priority, tail-chaining, late arrival, FPU/lazy stacking or hardware tests.',
        'emulator':engine_info(),'sourceHashes':{},'fpcSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
        'targets':{},'observerNegativeControls':{}}
    output=ROOT/'reports/f401-isr-investigation.json'
    tracked=['tests/investigate_f401_isr.py','tests/audit_f401_vectors.py','tests/compare_targets.py',
        'tests/reference/f401-vector-sources.json','compat/armbuild.py','compat/targets.py','compat/rtl.py',
        'tmp/unicorn-src/tests/unit/test_arm.c']
    report['sourceHashes']={p:sha(ROOT/p) for p in tracked if not p.startswith('tmp/')}
    report['unicornExceptionReference']={'upstreamFile':'tests/unit/test_arm.c','sha256':sha(ROOT/'tmp/unicorn-src/tests/unit/test_arm.c')}
    report['fpcAbiReference']={'source':'compiler/systems/i_embed.pas',
        'sha256':sha(ROOT/'fpc-arm/source/compiler/systems/i_embed.pas'),
        'observedSettings':'system_arm_embedded_info: stackalign=4, abi_default; no -CaEABI override. Wrapper aligns ISR body entry to 8, internal Pascal calls may remain 4-aligned.'}
    report['references']=['https://www.st.com/resource/en/programming_manual/DM00046982-.pdf#page=43',
        'https://github.com/unicorn-engine/unicorn/blob/2bf1098e0defd95dd28553e78f853412e0507958/tests/unit/test_arm.c']
    try:
        for name in ('STM32F401CC','STM32F401RC','STM32F401RE'):
            target=get_target(name);native.WORK=WORK/'native';compiler=native.prepare_native(target)
            row=report['targets'][name]={'stStartup':source_slots(target)[1],'targetProfile':target.report(),'builds':{}}
            jobs=[('native',False,()),('native-O5-SSA',False,('-O11111115','-SSA')),
                  ('debug',False,None),('release',False,None),('unit-debug',True,None),('unit-release',True,None)]
            for label,unit,options in jobs:
                fpc=options is None
                if fpc:out,built=build_fpc(target,label.removeprefix('unit-'),unit)
                else:
                    source,units=inputs(False,unit);native.WORK=WORK/'native'/label
                    out,built=native.build_native(compiler,target,source,units,options=options)
                data={'binSha256':built['sha256'],'flashBytes':built['flashBytes' if fpc else 'flashBinBytes'],
                      'staticRamBytes':built['staticRamBytes'],'cases':[]}
                data['memoryMap']=native.machine(target,None if fpc else compiler)
                if not fpc:
                    data['compilerInputs']=built['inputHashes']
                    data['probeInputs']={str(p.relative_to(ROOT)):sha(p) for p in [source,*units]}
                else:data['probeInputs']=built['probeInputs']
                row['builds'][label]=data
                for seed in (0,1,7,65535):
                    for process_stack in (False,True):
                        for offset,align in ((0,True),(4,True),(4,False)):
                            for vector,nested in ((44,False),(44,True),(15,False)):
                                data['cases'].append(observe(out,built,target,compiler,fpc,seed,vector,process_stack,offset,align,nested))
                if name=='STM32F401CC' and label=='release':
                    negative_messages={'callee-register':'Callee registers damaged','hardware-frame':'Hardware frame damaged',
                        'stack-pointer':'Handler MSP not restored','exc-return':'Invalid EXC_RETURN'}
                    for mutation,message in negative_messages.items():
                        try:observe(out,built,target,compiler,True,7,44,False,4,True,True,mutation)
                        except AssertionError as exc:
                            assert message in str(exc)
                            report['observerNegativeControls'][mutation]={'rejected':True,'diagnostic':str(exc)}
                        else:raise AssertionError('Observer accepted corrupted context')
                print(name,label,len(data['cases']),'modeled exception contexts passed',flush=True)
                output.write_text(json.dumps(report,indent=2)+'\n')
        builds=[b for row in report['targets'].values() for b in row['builds'].values()]
        cases=[c for b in builds for c in b['cases']]
        report['summary']={'images':len(builds),'contexts':len(cases),
            'nestedContexts':sum(c['execution']['nested'] for c in cases),
            'handlerReturns':sum(len(c['execution']['returns']) for c in cases),
            'independentValues':sum(len(c['values']) for c in cases),
            'wrapperBytesPerHandler':18,'observerNegativeControls':len(report['observerNegativeControls'])}
        assert report['summary']=={'images':18,'contexts':1296,'nestedContexts':324,'handlerReturns':1620,
            'independentValues':7776,'wrapperBytesPerHandler':18,'observerNegativeControls':4}
        report['status']='passed explicit ISR research; production checked separately'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:output.write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
