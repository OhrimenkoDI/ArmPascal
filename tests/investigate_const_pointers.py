"""Observe native ^const semantics; protected Flash prevents all probe writes.

This investigates MikroE output, not ARM Pascal support or hardware behavior.
Expected integers/bytes are independent of the legacy compiler. In particular,
qualifier bypasses are recorded as hazards, never a desired compatibility rule.
"""
import json
import struct
import shutil
from datetime import datetime,timezone
import compare_targets as native
from compat.targets import TARGETS
from run_nvic import write,sha
from emulator_version import engine_info
from unicorn import (Uc,UcError,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS,
    UC_HOOK_CODE,UC_HOOK_MEM_READ,UC_HOOK_MEM_WRITE,UC_HOOK_MEM_WRITE_PROT,
    UC_PROT_READ,UC_PROT_EXEC)
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_XPSR,UC_ARM_REG_PC

ROOT=native.ROOT;WORK=ROOT/'build/const-pointer-investigation';MARKER=0x600D008C
CASES={
 'flash_char':('var P:^const char;', 'P:=@FlashA;Results[0]:=byte(P^);Inc(P);Results[1]:=byte(P^);P:=@FlashB;Results[2]:=byte(P^);Results[3]:=SizeOf(P);Results[4]:=dword(P);Results[5]:=dword(@P);', [17,34,85,4,'FlashB','P']),
 'flash_byte':('var P:^const byte;', 'P:=@FlashA;Results[0]:=P^;Inc(P);Results[1]:=P^;P:=@FlashB;Results[2]:=P^;Results[3]:=SizeOf(P);Results[4]:=dword(P);Results[5]:=dword(@P);', [17,34,85,4,'FlashB','P']),
 'old_const':('const P:^byte;', 'P:=@FlashA;Results[0]:=P^;Inc(P);Results[1]:=P^;P:=@FlashB;Results[2]:=P^;Results[3]:=SizeOf(P);Results[4]:=dword(P);Results[5]:=dword(@P);', [17,34,85,4,'FlashB','P']),
 'ram_assign':('var P:^const byte;', 'RamA[0]:=91;P:=@RamA;Results[0]:=P^;Results[4]:=dword(P);', [91,0,0,0,'RamA',0]),
 'ram_write':('var P:^const byte;', 'RamA[0]:=91;P:=@RamA;P^:=92;Results[0]:=RamA[0];', 'reject'),
 'flash_write':('var P:^const byte;', 'P:=@FlashA;P^:=92;Results[0]:=P^;', 'reject'),
 'old_const_write':('const P:^byte;', 'P:=@FlashA;P^:=92;Results[0]:=P^;', 'reject'),
 'qualifier_loss':('var P:^const byte;Q:^byte;', 'P:=@FlashA;Q:=P;Results[0]:=Q^;Results[4]:=dword(Q);', [17,0,0,0,'FlashA',0]),
 'qualifier_gain':('var P:^const byte;Q:^byte;', 'RamA[0]:=91;Q:=@RamA;P:=Q;Results[0]:=P^;Results[4]:=dword(P);', [91,0,0,0,'RamA',0]),
 'loss_ram_write':('var P:^const byte;Q:^byte;', 'RamA[0]:=91;P:=@RamA;Q:=P;Q^:=92;Results[0]:=RamA[0];', [92,0,0,0,0,0]),
 'loss_flash_write':('var P:^const byte;Q:^byte;', 'P:=@FlashA;Q:=P;Q^:=92;Results[0]:=Q^;', 'flash-write'),
 'var_pointer':('var P:^const byte;procedure Change(var X:^const byte);begin X:=@FlashB;end;', 'P:=@FlashA;Change(P);Results[0]:=P^;Results[4]:=dword(P);', [85,0,0,0,'FlashB',0]),
 'var_pointee':('var P:^const byte;procedure Change(var X:byte);begin X:=92;end;', 'RamA[0]:=91;P:=@RamA;Change(P^);Results[0]:=RamA[0];', [92,0,0,0,0,0]),
 'var_flash_pointee':('var P:^const byte;procedure Change(var X:byte);begin X:=92;end;', 'P:=@FlashA;Change(P^);Results[0]:=P^;', 'flash-write'),
 'value_pointer':('var P:^const byte;function ReadOne(X:^const byte):byte;begin result:=X^;end;', 'P:=@FlashA;Results[0]:=ReadOne(P);', [17,0,0,0,0,0]),
 'table_cast':('var Table:array[2]of ^const char;', 'Table[0]:=@FlashA;Table[1]:=^const char(@FlashB);Results[0]:=byte(Table[0]^);Results[1]:=byte(Table[1]^);Results[2]:=SizeOf(Table);Results[3]:=dword(@Table[1])-dword(@Table[0]);Results[4]:=dword(Table[1]);Results[5]:=dword(@Table);', [17,85,8,4,'FlashB','Table']),
 'ram_cast':('var P:^const char;', 'RamA[0]:=91;P:=^const char(@RamA);Results[0]:=byte(P^);Results[4]:=dword(P);', [91,0,0,0,'RamA',0]),
 'word_flash':('var P:^const word;', 'P:=@FlashA;Results[0]:=P^;Inc(P);Results[1]:=P^;Results[3]:=SizeOf(P);', [0x2211,0x4433,0,4,0,0]),
}
PROFILES={'default':(), 'O4-SSA':('-O11111114','-SSA'), 'O5-SSA':('-O11111115','-SSA')}

def archive_inputs(compiler,built):
    # Native compilation may rebuild its working .emcl caches when options
    # change. Preserve each observed post-build artifact by content hash;
    # do not compare an old profile's library hash with the latest cache.
    root=ROOT/'build/native-const-pointer-inputs';root.mkdir(parents=True,exist_ok=True)
    artifacts={}
    for path,digest in built['inputHashes'].items():
        source=compiler/path
        assert sha(source)==digest,(path,'changed before evidence archive')
        destination=root/(digest+source.suffix)
        if not destination.exists():shutil.copy2(source,destination)
        assert sha(destination)==digest,(path,'evidence archive corrupt')
        artifacts[path]=destination.relative_to(ROOT).as_posix()
    return artifacts

def observe(out,built,target,compiler,name,expected):
    config=native.machine(target,compiler)
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(config['cpuModel'])
    for base,size in config['regions']:cpu.mem_map(base,size)
    for base,size in config['ramRegions']:cpu.mem_write(base,b'\xa5'*size)
    image=(out/(name+'.bin')).read_bytes();base=config['flashBase']
    cpu.mem_write(base,image);cpu.mem_protect(base,config['regions'][0][1],UC_PROT_READ|UC_PROT_EXEC)
    symbols={s['name']:s['address'] for s in built['symbols']}
    def address(name):return symbols['_'+name]
    for label,raw in [('FlashA',bytes([17,34,51,68])),('FlashB',bytes([85,102,119,136]))]:
        if '_'+label not in symbols:continue
        offset=address(label)-base
        assert 0<=offset<=len(image)-len(raw),(label,'not in image')
        assert image[offset:offset+4]==raw
    for label in ('P','Q','Table','Results','RamA'):
        if '_'+label in symbols:
            assert any(a<=address(label)<a+n for a,n in config['ramRegions']),(label,'not in RAM')
    sp,reset=struct.unpack('<II',image[:8]);cpu.reg_write(UC_ARM_REG_SP,sp);cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    state={'done':False,'main':False,'protectedWrites':[],'dataReads':[],'pointerWrites':[]}
    result_address=address('Results');pointer_spans=[(address(n),8 if n=='Table' else 4) for n in ('P','Q','Table') if '_'+n in symbols]
    data_spans=[(address(n),4) for n in ('FlashA','FlashB') if '_'+n in symbols]
    def code(uc,pc,size,user):
        if pc==address('main'):state['main']=True
    def read(uc,access,addr,size,value,user):
        if state['main'] and any(a<=addr<a+n for a,n in data_spans):
            state['dataReads'].append({'address':addr,'bytes':size,'pc':uc.reg_read(UC_ARM_REG_PC)})
    def write_hook(uc,access,addr,size,value,user):
        if state['main'] and any(a<=addr<a+n for a,n in pointer_spans):
            state['pointerWrites'].append({'address':addr,'bytes':size,'value':value,'pc':uc.reg_read(UC_ARM_REG_PC)})
        if addr==result_address+24 and value==MARKER:
            state['done']=True;uc.emu_stop()
    def blocked(uc,access,addr,size,value,user):
        state['protectedWrites'].append({'address':addr,'bytes':size,'value':value,'pc':uc.reg_read(UC_ARM_REG_PC),'afterMain':state['main']})
        return False
    cpu.hook_add(UC_HOOK_CODE,code);cpu.hook_add(UC_HOOK_MEM_READ,read)
    cpu.hook_add(UC_HOOK_MEM_WRITE,write_hook);cpu.hook_add(UC_HOOK_MEM_WRITE_PROT,blocked)
    error=None
    try:cpu.emu_start(reset,0,count=2000000)
    except UcError as exc:error=str(exc)
    if expected=='flash-write':
        assert error and 'WRITE_PROT' in error,error
        assert not state['done'] and len(state['protectedWrites'])==1,state
        fault=state['protectedWrites'][0]
        assert (fault['address'],fault['bytes'],fault['value'],fault['afterMain'])==(address('FlashA'),1,92,True),fault
        assert bytes(cpu.mem_read(address('FlashA'),4))==bytes([17,34,51,68])
        return {'outcome':'qualifier bypass emits store into protected Flash','executionError':error,'flashBase':base,**state}
    assert error is None,error
    assert state['done'] and not state['protectedWrites'],state
    values=list(struct.unpack('<6I',cpu.mem_read(result_address,24)))
    oracle=[address(x) if isinstance(x,str) else x for x in expected]
    assert values==oracle,(values,oracle)
    assert all(w['bytes']==4 and w['address']%4==0 for w in state['pointerWrites']),state
    if name=='table_cast':
        # Some native targets call zero-initialization after entering _main.
        # Preserve these stores in the evidence; compare descriptor addresses
        # separately from those legitimate zero stores.
        writes=[w for w in state['pointerWrites'] if w['value']!=0]
        assert [(w['address'],w['value']) for w in writes]==[(address('Table'),address('FlashA')),(address('Table')+4,address('FlashB'))],writes
        assert [r['bytes'] for r in state['dataReads']]==[1,1]
    if name in ('flash_char','flash_byte','old_const'):assert [r['bytes'] for r in state['dataReads']]==[1,1,1],state
    if name=='word_flash':assert [r['bytes'] for r in state['dataReads']]==[2,2],state
    return {'outcome':'completed','values':values,'checkedValues':6,'flashBase':base,**state}

def main():
    tracked=['tests/investigate_const_pointers.py','tests/compare_targets.py','tests/compare_sizes.py','tests/run_nvic.py','tests/emulator_version.py','compat/targets.py']
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
        'scope':'Native MikroE investigation only. Real ARM instructions executed in emulator with read-only Flash. No ARM Pascal implementation claim, GPIO or USB execution.',
                'sourceHashes':{p:sha(ROOT/p) for p in tracked},'emulator':engine_info(),'profiles':PROFILES,'targets':{}}
    try:
        for target in TARGETS.values():
            native.WORK=WORK/'compiler-copies'/target.name;compiler=native.prepare_native(target)
            target_row={};report['targets'][target.name]=target_row
            for profile,options in PROFILES.items():
                rows={};target_row[profile]=rows
                for name,(decl,body,expected) in CASES.items():
                    source=write(WORK/'input'/(name+'.mpas'),'program '+name+';\nconst FlashA:array[4]of byte=(17,34,51,68);FlashB:array[4]of byte=(85,102,119,136);\nvar RamA:array[4]of byte;Results:array[0..6]of dword;\n'+decl+'\nbegin\n'+''.join(f'Results[{i}]:=0;\n' for i in range(6))+body+f'\nResults[6]:=${MARKER:X};while true do;end.')
                    native.WORK=WORK/'cases'/target.name/profile/name
                    row={'sourceSha256':sha(source)};rows[name]=row
                    try:out,built=native.build_native(compiler,target,source,[],options=options)
                    except RuntimeError as exc:
                        assert expected=='reject',(target.name,profile,name,str(exc)[-1800:])
                        assert 'Constant cannot be assigned to' in str(exc),str(exc)[-1800:]
                        row.update(outcome='rejected',diagnostic=str(exc)[-1500:])
                        continue
                    assert expected!='reject',(name,'unexpected acceptance')
                    row.update(binSha256=built['sha256'],inputHashes=built['inputHashes'],inputArtifacts=archive_inputs(compiler,built),flashBytes=built['flashBinBytes'],staticRamBytes=built['staticRamBytes'],listingSha256=sha(out/(name+'.lst')))
                    row.update(observe(out,built,target,compiler,name,expected))
                assert rows['flash_byte']['binSha256']==rows['old_const']['binSha256'],'Legacy const pointer differs from ^const byte'
                print(target.name,profile,'18 cases checked; qualifier bypass confirmed in protected emulator',flush=True)
        rows=[r for t in report['targets'].values() for p in t.values() for r in p.values()]
        report['summary']={'cases':len(rows),'compiledImages':sum('binSha256'in r for r in rows),'completedImages':sum(r['outcome']=='completed' for r in rows),'checkedValues':sum(r.get('checkedValues',0) for r in rows),'compileRejections':sum(r['outcome']=='rejected' for r in rows),'protectedFlashWriteAttempts':sum(len(r.get('protectedWrites',[])) for r in rows)}
        report['status']='passed'
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:(ROOT/'reports/const-pointer-investigation.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())

if __name__=='__main__':main()
