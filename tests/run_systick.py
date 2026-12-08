"""Execute real ARM code against an independent, non-ticking SysTick MMIO model."""
import json,struct
import apc
from compat.targets import get_target
from emulator_version import engine_info
from run_nvic import write,sha
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS,UC_HOOK_CODE,UC_HOOK_MEM_READ,UC_HOOK_MEM_WRITE,UC_MEM_READ,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import UC_CPU_ARM_CORTEX_M4,UC_CPU_ARM_CORTEX_M7,UC_ARM_REG_SP,UC_ARM_REG_XPSR

ROOT=apc.ROOT;WORK=ROOT/'build/systick-tests';MARKER=0x600D0087
CTRL=0xE000E010;LOAD=CTRL+4;VAL=CTRL+8
# This table supplies source spellings, not expected instruction bytes.
OPS=[('write','STK_CTRL',v) for v in (0,7)]+[('write','STK_LOAD',v) for v in (0,1,0xffffff)]+[('write','STK_VAL',v) for v in (0,0xffffff)]
for bit,names in enumerate((('ENABLE','B0','0'),('TICKINT','B1','1'),('CLKSOURCE','B2','2'))):
    for name in names:
        for value in (0,1):OPS.extend([('field-write','STK_CTRL.'+name,(bit,value)),('field-read','STK_CTRL.'+name,bit)])
for bit,name in enumerate(('ENABLE_bit','TICKINT_bit','CLKSOURCE_bit')):
    for value in (0,1):OPS.extend([('field-write',name,(bit,value)),('field-read',name,bit)])
OPS += [('field-read',name,16) for name in ('STK_CTRL.COUNTFLAG','STK_CTRL.B16','STK_CTRL.16','COUNTFLAG_bit')]
OPS += [('read',name,0) for name in ('STK_CTRL','STK_LOAD','STK_VAL')]
READS=2+sum(op.endswith('read') for op,_,_ in OPS)
INVALID={3:'APCSysTickWriteCtrl(InputValue)',4:'APCSysTickWriteLoad(InputValue)',5:'APCSysTickWriteVal(InputValue)',6:'APCSysTickWriteField(InputValue,1)',7:'X:=APCSysTickReadField(InputValue)',8:'APCSysTickWriteField(0,InputValue)'}
BAD=[(3,8),(3,0xffffffff),(4,0x1000000),(4,0xffffffff),(5,0x1000000),(5,0xffffffff),(6,3),(6,16),(7,3),(7,17),(8,2),(8,0xffffffff)]
VALID_MODES=(0,1,2,9,10)

def prepare(form):
    declarations=f'var Results:array[0..{READS}]of dword;Mode,InputValue,X:dword;\n'
    lines=['procedure RunProbe;begin',
        'case Mode of',
        '0:begin Results[0]:=STK_CTRL;Results[1]:=STK_CTRL;end;',
        '1:begin STK_VAL:=$FFFFFF;Results[0]:=STK_VAL;Results[1]:=STK_CTRL;end;',
        '2:begin STK_CTRL.TICKINT:=1;Results[0]:=STK_CTRL;Results[1]:=STK_CTRL;end;',
        '9:begin STK_CTRL:=0;Results[0]:=STK_CTRL;Results[1]:=STK_CTRL;end;',
        '10:begin Results[0]:=STK_LOAD;Results[1]:=STK_VAL;end;']
    lines += [f'{mode}:begin {code};end;' for mode,code in INVALID.items()]
    lines+=['end;'];index=2
    for op,name,value in OPS:
        if op.endswith('read'):lines.append(f'Results[{index}]:={name};');index+=1
        else:lines.append(f'{name}:=${(value[1] if op=="field-write" else value):X};')
    assert index==READS
    lines += [f'Results[{READS}]:=${MARKER:X};end;']
    body='\n'.join(lines)
    if form=='program':return write(WORK/'input/program/SysTickProbe.mpas','program SysTickProbe;'+declarations+body+'begin RunProbe;while true do;end.'),[]
    unit=write(WORK/'input/unit/SysTickBody.mpas','unit SysTickBody;'+declarations+'procedure RunProbe;implementation\n'+body+'end.')
    return write(WORK/'input/unit/SysTickProbe.mpas','program SysTickProbe;uses SysTickBody;begin RunProbe;while true do;end.'),[unit]

def expected(mode,initial):
    """Behavioral oracle independent of generated access helper implementations."""
    ctrl=initial;load=0x654321;current=0x123456;values=[];traces=[]
    def read(address):
        nonlocal ctrl
        value={CTRL:ctrl,LOAD:load,VAL:current}[address]
        traces.append(('read',address,4,value))
        if address==CTRL:ctrl &= 7
        return value
    def store(address,value):
        nonlocal ctrl,load,current
        traces.append(('write',address,4,value))
        if address==CTRL:ctrl=(ctrl&0x10000)|value
        elif address==LOAD:load=value
        else:current=0;ctrl &= 7
    def field(bit,value):
        previous=read(CTRL)
        # Defined writable fields; COUNTFLAG must never be copied into a store.
        updated=sum((value if b==bit else (previous>>b)&1)<<b for b in range(3))
        store(CTRL,updated)
    if mode==0:values += [read(CTRL),read(CTRL)]
    elif mode==1:store(VAL,0xffffff);values += [read(VAL),read(CTRL)]
    elif mode==2:field(1,1);values += [read(CTRL),read(CTRL)]
    elif mode==9:store(CTRL,0);values += [read(CTRL),read(CTRL)]
    elif mode==10:values += [read(LOAD),read(VAL)]
    else:raise AssertionError(('Unknown valid mode',mode))
    addresses={'STK_CTRL':CTRL,'STK_LOAD':LOAD,'STK_VAL':VAL}
    for op,name,value in OPS:
        if op=='read':values.append(read(addresses[name]))
        elif op=='write':store(addresses[name],value)
        elif op=='field-read':values.append((read(CTRL)>>value)&1)
        else:field(*value)
    return values,traces

def observe(out,target,mode,initial,input_value=0,mutation=None,oracle=expected,read_count=READS,initial_current=0x123456):
    data=bytearray((out/'SysTickProbe.bin').read_bytes())
    symbols={p[2]:int(p[0],16) for line in (out/'SysTickProbe.symbols.txt').read_text().splitlines() if len(p:=line.split())==3}
    def symbol(part):
        found=[v for k,v in symbols.items() if part in k];assert len(found)==1,(part,found);return found[0]
    run=symbol('_$$_RUNPROBE');result=symbol('_$$_RESULTS');modevar=symbol('_$$_MODE');valuevar=symbol('_$$_INPUTVALUE')
    if mutation:
        name='LOADREGISTER' if mutation.startswith('read') else 'STOREREGISTER'
        offset=symbol('MIKROSYSTICKF401_$$_'+name)-target.flash_base
        assert data[offset:offset+2]==(b'\x00\x68' if name=='LOADREGISTER' else b'\x01\x60')
        data[offset:offset+2]={'read-width':b'\x00\x78','write-width':b'\x01\x80','write-address':b'\x41\x60'}[mutation]
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7 if target.cpu=='cortex-m7' else UC_CPU_ARM_CORTEX_M4)
    if target.name=='STM32F767ZI':cpu.mem_map(0x20000000,0x20000)
    cpu.mem_map(target.flash_base,target.flash_bytes);cpu.mem_write(target.flash_base,bytes(data));cpu.mem_protect(target.flash_base,target.flash_bytes,UC_PROT_READ|UC_PROT_EXEC)
    cpu.mem_map(target.ram_base,target.ram_bytes);cpu.mem_map(0xE000E000,0x2000)
    sp,entry=struct.unpack_from('<II',data);cpu.reg_write(UC_ARM_REG_SP,sp);cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    state={CTRL:initial,LOAD:0x654321,VAL:initial_current};traces=[];instructions=[];positions=[];started=[];done=[];stopped=[]
    def code(uc,pc,size,user):
        if pc==run:
            started.append(True);uc.mem_write(modevar,struct.pack('<I',mode));uc.mem_write(valuevar,struct.pack('<I',input_value))
        if started:instructions.append(bytes(uc.mem_read(pc,size)).hex())
        if pc==symbols['_haltproc']:stopped.append(True);uc.emu_stop()
    def memory(uc,access,address,size,value,user):
        if started and 0xE000E000<=address<0xE0010000:
            if access==UC_MEM_READ:
                value=state.get(address,0xBADADD00);uc.mem_write(address,struct.pack('<I',value))
                if address==CTRL:state[CTRL]&=7
            else:
                if address==CTRL:state[CTRL]=(state[CTRL]&0x10000)|(value&7)
                elif address==LOAD:state[LOAD]=value&0xffffff
                elif address==VAL:state[VAL]=0;state[CTRL]&=7
            traces.append(('read' if access==UC_MEM_READ else 'write',address,size,value));positions.append(len(instructions)-1)
        if access!=UC_MEM_READ and address==result+read_count*4 and value==MARKER:done.append(True);uc.emu_stop()
    cpu.hook_add(UC_HOOK_CODE,code);cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory)
    cpu.emu_start(entry,0,count=200000)
    assert len(started)==1
    if mode in INVALID:
        assert stopped and not done and not traces,('guard',mode,traces)
        return {'mode':mode,'input':input_value,'outcome':'halt-before-MMIO'}
    values,trace=oracle(mode,initial)
    assert traces==trace,('trace',mode,initial,traces,trace)
    assert done and not stopped
    actual=list(struct.unpack('<'+str(read_count)+'I',cpu.mem_read(result,read_count*4)))
    assert actual==values,('values',actual,values)
    controls=[i for i,t in enumerate(traces) if t[:2]==('write',CTRL)]
    for i in controls:
        segment=instructions[positions[i]+1:positions[i+1] if i+1<len(positions) else len(instructions)]
        assert segment.count('bff34f8f')==segment.count('bff36f8f')==1
        assert segment.index('bff34f8f')<segment.index('bff36f8f')
    return {'mode':mode,'initialCtrl':initial,'values':actual,'mmioAccesses':len(traces),'controlBarrierPairs':len(controls)}

def main():
    tracked=['tests/run_systick.py','tests/test_systick.py','libraries/stm32/MikroSysTickF401.pas','compat/systick.py','compat/libraries.py','compat/frontend.py','compat/armbuild.py','apc.py','tests/run_nvic.py','tests/emulator_version.py']
    report={'status':'running','hardwareTested':False,'scope':'Actual ARM instructions; independent non-ticking MMIO model. No interrupt delivery, timer frequency or physical timing claim.',
        'emulator':engine_info(),'sourceHashes':{p:sha(ROOT/p) for p in tracked},'fpcSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),'images':[],'negativeControls':[]}
    output=ROOT/'reports/systick-tests.json'
    try:
        for name in ('STM32F401CC','STM32F401RC','STM32F401RE'):
            for form in ('program','unit'):
                source,units=prepare(form)
                for profile in ('debug','release'):
                    out=WORK/name/form/profile;built=apc.build(source,units,out,profile,target=name,libraries=['systick-f401'])
                    assert (out/'generated/MikroSysTickF401.pas').read_bytes()==(ROOT/'libraries/stm32/MikroSysTickF401.pas').read_bytes()
                    rows=[observe(out,get_target(name),mode,bits|(flag<<16)) for mode in VALID_MODES for bits in range(8) for flag in range(2)]
                    rows += [observe(out,get_target(name),mode,0,input_value=value) for mode,value in BAD]
                    report['images'].append({'target':name,'form':form,'profile':profile,'binSha256':built['sha256'],'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'sourceSha256':sha(source),'cases':rows})
                    print(name,form,profile,len(rows),'SysTick cases passed',flush=True)
        for mutation in ('read-width','write-width','write-address'):
            try:observe(out,get_target(name),0,0x10007,mutation=mutation)
            except AssertionError as exc:
                assert len(exc.args)==1 and isinstance(exc.args[0],tuple) and exc.args[0][0]=='trace',('Mutation failed before trace validation',mutation,exc.args)
                report['negativeControls'].append(mutation)
            else:raise AssertionError('Observer accepted corruption: '+mutation)
        report['summary']={'images':len(report['images']),'cases':sum(len(r['cases']) for r in report['images']),'valuesPerValidCase':READS,'validCasesPerImage':len(VALID_MODES)*16,'invalidCasesPerImage':len(BAD),'negativeControls':len(report['negativeControls'])}
        report['status']='passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:output.write_bytes((json.dumps(report,indent=2)+'\n').encode())

if __name__=='__main__':main()
