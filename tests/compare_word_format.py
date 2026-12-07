"""Exhaustive Word formatting plus bounded instruction measurements, no hardware."""
import json
import shutil
import struct
import subprocess
import compare_targets as native
from emulator_version import engine_info
from compat.targets import TARGETS
from compat import armbuild
import apc
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS,UC_HOOK_CODE,UC_HOOK_MEM_READ,UC_HOOK_MEM_WRITE,UC_MEM_READ,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_XPSR,UC_ARM_REG_PC,UC_ARM_REG_LR

ROOT=native.ROOT
WORK=ROOT/'build/word-format-comparison'
BASE_COMMIT='3af50bb'
SAMPLES=[0,1,9,10,99,100,999,1000,9999,10000,65535]
OLD='''  repeat
    Dest[i] := 48 + Value mod 10;
    Value := Value div 10;
    Dec(i);
  until Value = 0;'''
NEW='''  repeat
    { Exact floor(Value/10) for every 16-bit unsigned Value; product fits 32 bits. }
    Product := LongWord(Value) * 52429;
    Quotient := Product shr 19;
    Dest[i] := 48 + Value - Quotient * 10;
    Value := Quotient;
    Dec(i);
  until Value = 0;'''


def digest(values):
    result=0x811C9DC5
    for value in values:
        for byte in f'{value:5d}\0'.encode('ascii'):result=((result^byte)*16777619)&0xffffffff
    return result


def variant_paths():
    base=subprocess.check_output(['git','show',BASE_COMMIT+':compat/runtime/MikroStrings.pas'],cwd=ROOT).decode('ascii').replace('\r\n','\n')
    assert base.count(OLD)==1
    signature='procedure MikroWordToStr(Value: Word; var Dest: array of Byte);\nvar i: SizeInt;'
    assert base.count(signature)==1
    candidate=base.replace(OLD,NEW).replace(signature,signature+'\n    Product, Quotient: LongWord;')
    paths={}
    for name,text in [('division',base),('reciprocal',candidate)]:
        folder=WORK/'runtime'/name;folder.mkdir(parents=True,exist_ok=True)
        for unit in ['MikroTypes.pas','MikroCompat.pas']:shutil.copy2(ROOT/'compat/runtime'/unit,folder/unit)
        (folder/'MikroStrings.pas').write_bytes(text.replace('\n','\r\n').encode('ascii'))
        paths[name]=folder
    return paths


def build_variant(source,out,profile,target,runtime):
    original=armbuild.build
    def patched(cfg,profile,module):
        cfg=dict(cfg)
        cfg['unitPaths']=[runtime if p==ROOT/'compat/runtime' else p for p in cfg['unitPaths']]
        return original(cfg,profile,module)
    armbuild.build=patched
    try:return apc.build(source,[],out,profile,target=target.name)
    finally:armbuild.build=original


def execute(out,built,target,compiler=None,*,sample=False):
    is_native=compiler is not None
    symbols=built['symbols'] if is_native else [
        {'address':int(p[0],16),'name':p[2]} for line in (out/'WordFormatProbe.symbols.txt').read_text().splitlines() if len(p:=line.split())==3]
    def named(name):
        matches=[s['address'] for s in symbols if s['name']=='_'+name or s['name'].upper().endswith('_$$_'+name.upper())]
        assert len(matches)==1,(name,matches)
        return matches[0]
    config=native.machine(target,compiler)
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(config['cpuModel'])
    for base,size in config['regions']:cpu.mem_map(base,size)
    for base,size in config['ramRegions']:cpu.mem_write(base,b'\xa5'*size)
    data=(out/'WordFormatProbe.bin').read_bytes()
    cpu.mem_write(config['flashBase'],data)
    cpu.mem_protect(config['flashBase'],config['regions'][0][1],UC_PROT_READ|UC_PROT_EXEC)
    sp,reset=struct.unpack('<II',data[:8]);cpu.reg_write(UC_ARM_REG_SP,sp);cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    counters={'calls':0,'instructions':0,'dataReads':0,'dataWrites':0,'observedStackBytes':0}
    state={'return':None,'sp':sp,'injected':False}
    if sample:
        addresses={name:named(name) for name in ['BenchConvert','InputValues','IterationCount','SampleMode']}
        entries=[s['address'] for s in symbols if s['name']=='_WordToStr' or s['name'].startswith('MIKROSTRINGS_$$_MIKROWORDTOSTR$')]
        assert len(entries)==1,entries
        def code(uc,pc,length,user):
            if pc==addresses['BenchConvert']:
                assert not state['injected']
                uc.mem_write(addresses['InputValues'],struct.pack('<11H',*SAMPLES))
                uc.mem_write(addresses['IterationCount'],struct.pack('<I',len(SAMPLES)))
                uc.mem_write(addresses['SampleMode'],b'\xff'*4);state['injected']=True
            if state['return']==pc:state['return']=None
            if pc==entries[0]:
                assert state['return'] is None
                state['return']=uc.reg_read(UC_ARM_REG_LR)&~1
                state['sp']=uc.reg_read(UC_ARM_REG_SP);counters['calls']+=1
            if state['return'] is not None:
                counters['instructions']+=1
                counters['observedStackBytes']=max(counters['observedStackBytes'],state['sp']-uc.reg_read(UC_ARM_REG_SP))
        def memory(uc,access,addr,size,value,user):
            if state['return'] is not None:counters['dataReads' if access==UC_MEM_READ else 'dataWrites']+=1
        cpu.hook_add(UC_HOOK_CODE,code)
        cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory)
    stop=named('ProbeDone')
    cpu.emu_start(reset,stop,count=400000000)
    assert cpu.reg_read(UC_ARM_REG_PC)==stop,(target.name,'probe did not complete',hex(cpu.reg_read(UC_ARM_REG_PC)),
        'Calls',struct.unpack('<I',cpu.mem_read(named('Calls'),4))[0],'stop',hex(stop))
    values=list(struct.unpack('<4I',cpu.mem_read(named('Results'),16)))
    expected=[digest(SAMPLES if sample else range(65536)),len(SAMPLES) if sample else 65536,0,0x600D0039]
    assert values==expected,(target.name,values,expected)
    if sample:assert state['injected'] and state['return'] is None and counters['calls']==len(SAMPLES),counters
    return {'values':values,**({'counters':counters} if sample else {})}


def main():
    source=ROOT/'tests/fixtures/WordFormatProbe.mpas'
    paths=variant_paths()
    assert all(((v*52429)>>19)==v//10 for v in range(65536))
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),'baseCommit':BASE_COMMIT,
            'probeSha256':native.sizes.sha(source),'runtimeSha256':{k:native.sizes.sha(v/'MikroStrings.pas') for k,v in paths.items()},
            'metric':'Instructions/data accesses, not cycles or hardware time. Routine entry through return; caller BL and startup excluded.',
            'samples':SAMPLES,'exhaustiveValuesPerBuild':65536,'targets':{}}
    try:
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target)
            out,built=native.build_native(compiler,target,source,[])
            row={'native':{'binSha256':built['sha256'],'inputs':built['inputHashes'],'flashBytes':built['flashBinBytes'],
                 'staticRamBytes':built['staticRamBytes'],'exhaustive':execute(out,built,target,compiler),
                 'sample':execute(out,built,target,compiler,sample=True)},'variants':{}}
            report['targets'][target.name]=row
            for name,runtime in paths.items():
                for profile in ['debug','release']:
                    out=WORK/target.name/name/profile
                    built=build_variant(source,out,profile,target,runtime)
                    row['variants'][name+'-'+profile]={'binSha256':built['sha256'],'flashBytes':built['flashBytes'],
                        'staticRamBytes':built['staticRamBytes'],'exhaustive':execute(out,built,target),
                        'sample':execute(out,built,target,sample=True)}
                    print(target.name,name,profile,'65536 values and 11 sampled calls passed',flush=True)
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/word-format-comparison.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
