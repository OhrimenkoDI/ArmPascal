"""Execute real NOP instructions; check registers and flags after every NOP."""
from datetime import datetime,timezone
import json,hashlib
from unittest.mock import patch
import apc,compare_targets as native,run_record_layout as layout,run_record_strings as strings
from compat.targets import TARGETS
from emulator_version import engine_info
from unicorn import UC_HOOK_CODE
import unicorn.arm_const as regs
ROOT=apc.ROOT;WORK=ROOT/'build/nop-tests';MARKER=0x600D009C;ARMED=0xA14E009C
EXPECTED=[10,0x1234ABCD]
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def prepare():
    variables='var Results:array[0..2]of dword;Armed,Counter,I,K,Canary:dword;\n'
    routine='procedure DoNop;begin Nop;end;\n'
    body='''begin
Canary:=$1234ABCD;Counter:=0;Armed:=$A14E009C;
Nop;Inc(Counter);
Nop();Inc(Counter);
I:=0;while I<3 do begin Nop;Inc(Counter);Inc(I);end;
if true then begin Nop;Inc(Counter);end;
if false then Nop else begin Nop;Inc(Counter);end;
K:=0;repeat Nop;Inc(Counter);Inc(K);until K=2;
DoNop();Inc(Counter);
Results[0]:=Counter;Results[1]:=Canary;
Results[2]:=$600D009C;while true do;end.
'''
    texts={'NopProbe':'program NopProbe;\n'+variables+routine+body,
           'NopWorker':'unit NopWorker;procedure DoNop;implementation\n'+routine+'end.\n',
           'NopImportProbe':'program NopImportProbe;uses NopWorker;\n'+variables+body}
    texts['NativeNopProbe']=texts['NopProbe'].replace('program NopProbe;','program NativeNopProbe;').replace('Nop()','Nop')
    folder=WORK/'inputs';folder.mkdir(parents=True,exist_ok=True);paths={}
    for name,text in texts.items():
        path=folder/(name+'.mpas');path.write_bytes(text.replace('\n','\r\n').encode('ascii'));paths[name]=path
    return paths

def traced(module,address,run,*,mutate_pc=None,expected_nops=10):
    original=module.Uc;events=[];pending=[];mutated=[]
    registers=[getattr(regs,'UC_ARM_REG_R'+str(i)) for i in range(13)]+[regs.UC_ARM_REG_SP,regs.UC_ARM_REG_LR]
    def state(cpu):return [cpu.reg_read(r) for r in registers]+[cpu.reg_read(regs.UC_ARM_REG_XPSR)&0xF8000000]
    def factory(*args,**kwargs):
        cpu=original(*args,**kwargs)
        def hook(cpu,pc,size,user):
            if pending:
                previous,before=pending.pop();after=state(cpu)
                assert before==after,('NOP changed registers/flags',hex(previous),before,after)
            if int.from_bytes(cpu.mem_read(address,4),'little')!=ARMED:return
            if size==2 and bytes(cpu.mem_read(pc,2)) in (b'\x00\xbf',b'\xc0\x46'):
                events.append(pc);pending.append((pc,state(cpu)))
                if mutate_pc==pc:
                    cpu.reg_write(regs.UC_ARM_REG_R0,cpu.reg_read(regs.UC_ARM_REG_R0)^1)
        start=cpu.emu_start
        def begin(*args,**kwargs):
            cpu.hook_add(UC_HOOK_CODE,hook)
            return start(*args,**kwargs)
        cpu.emu_start=begin
        return cpu
    with patch.object(module,'Uc',factory):result=run()
    assert len(events)==expected_nops,('executed NOP count',len(events),events)
    return result,{'executedNops':len(events),'pcs':events,'registersAndFlagsUnchanged':True}

def main():
    paths=prepare();tracked=['tests/run_nop.py','tests/run_record_layout.py','tests/run_record_strings.py','tests/compare_targets.py','apc.py']
    tracked+=sorted(p.relative_to(ROOT).as_posix() for p in (ROOT/'compat').glob('*.py'))
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
      'compilerSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),'emulator':engine_info(),
      'sourceHashes':{p:sha(ROOT/p) for p in tracked},'inputHashes':{str(p.relative_to(ROOT)):sha(p) for p in paths.values()},
      'expected':EXPECTED,'images':[],'scope':'Parameterless NOP statements: Thumb BF00 or 46C0 (MOV R8,R8), checked registers/flags. No hardware, timing or arbitrary ASM support.',
      'instructionReference':'https://support.arm.com/documentation/dui0489/i/arm-and-thumb-instructions/nop?lang=en'}
    try:
        target=TARGETS['STM32F401CC'];native.WORK=WORK/'native';compiler=native.prepare_native(target)
        out,built=native.build_native(compiler,target,paths['NativeNopProbe'],[])
        address=next(s['address'] for s in built['symbols'] if s['name']=='_Armed')
        values,trace=traced(strings,address,lambda:strings.native_values(out,built,target,compiler,'NativeNopProbe',2,MARKER))
        assert values==EXPECTED,values
        report['native']={'target':target.name,'values':values,'trace':trace,'imageSha256':built['sha256'],'compilerSha256':sha(compiler/'mPARM.exe')}
        for target in TARGETS.values():
            for name in ('NopProbe','NopImportProbe'):
                for profile in ('debug','release'):
                    units=[] if name=='NopProbe' else [paths['NopWorker']]
                    out=WORK/target.name/name/profile;built=apc.build(paths[name],units,out,profile,target=target.name)
                    symbols={p[2]:int(p[0],16) for line in (out/(name+'.symbols.txt')).read_text().splitlines() if len(p:=line.split())==3}
                    address=next(v for k,v in symbols.items() if k.endswith('_$$_ARMED'))
                    run=lambda:layout.observe(out,name,2,MARKER,target)
                    (values,stats),trace=traced(layout,address,run)
                    assert values==EXPECTED,(target.name,name,profile,values)
                    if target.name=='STM32F401CC' and name=='NopProbe' and profile=='debug':
                        try:traced(layout,address,run,mutate_pc=trace['pcs'][0])
                        except AssertionError as exc:
                            assert 'NOP changed registers/flags' in str(exc),str(exc)
                            report['negativeControl']={'status':'detected','injected':'R0 corruption after NOP pre-state capture','imageUnchanged':sha(out/(name+'.bin'))==built['sha256']}
                        else:raise AssertionError('State corruption was not detected')
                    report['images'].append({'target':target.name,'probe':name,'profile':profile,'imageSha256':built['sha256'],'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'values':values,'trace':trace,'execution':stats})
                print(target.name,name,'Debug/Release passed',flush=True)
        assert report['negativeControl']['imageUnchanged']
        report['status']='passed';report['summary']={'images':len(report['images']),'checkedValues':sum(len(x['values']) for x in report['images']),'checkedNops':sum(x['trace']['executedNops'] for x in report['images'])}
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:(ROOT/'reports/nop-tests.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
if __name__=='__main__':main()
