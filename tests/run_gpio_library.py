"""Own F401 GPIO unit: register-state model, native defects, no hardware."""
import json,struct,hashlib
from pathlib import Path
import compare_targets as native
from compat.targets import TARGETS
from compat.armbuild import build
from compat.rtl import ensure_compact_rtl
from emulator_version import engine_info
import apc
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS,UC_HOOK_MEM_READ,UC_HOOK_MEM_WRITE,UC_HOOK_CODE,UC_MEM_READ,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_XPSR

ROOT=native.ROOT;WORK=ROOT/'build/gpio-library-tests';MARKER=0x600D0076
LIB=ROOT/'libraries/stm32/MikroGPIOF401.pas'
RCC=0x40023830;PORTS=[0x40020000,0x40020400,0x40020800]
OFFSETS=[0,4,8,12,16,20,28,32,36]
MASKS=list(dict.fromkeys([0,*[1<<i for i in range(16)],0xff,0xff00,0xffff,3,0x804,0x101,0x5555,0xaaaa,0x7fff,0xfffe]))
CASES=[dict(port=p,mask=m,output=o,seed=s) for p in PORTS for o in (False,True) for s in (0,1) for m in MASKS]
PUBLIC_COUNT=22
COUNT=len(CASES)*10+PUBLIC_COUNT


def write(path,text):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(text.replace('\r\n','\n').replace('\n','\r\n').encode('ascii'));return path


def source():
    # Same procedure calls and arguments; FPC adds only its own USES and mode.
    text='''program NativeGPIOProbe;
type TProbePort=^dword;
const Masks:array[0..MASKMAX]of word=(MASKS);
var Results:array[0..COUNT]of dword;Phase:dword;
PortIndex,Operation,SeedIndex,MaskIndex,ResultIndex:word;PinMask:word;Address:dword;
procedure SetPhase(Value:dword);begin Phase:=Value;end;
function ProbeRead(Value:dword):dword;begin Result:=TProbePort(Value)^;end;
begin
Phase:=0;ResultIndex:=PUBLIC_COUNT;
PUBLIC_VALUES
for PortIndex:=0 to 2 do begin
  Address:=$40020000+dword(PortIndex)*$400;
  for Operation:=0 to 1 do
    for SeedIndex:=0 to 1 do
      for MaskIndex:=0 to MASKMAX do begin
        PinMask:=Masks[MaskIndex];SetPhase(Phase+1);
        if Operation=0 then GPIO_Digital_Input(TProbePort(Address),PinMask)
        else GPIO_Digital_Output(TProbePort(Address),PinMask);
        Results[ResultIndex]:=ProbeRead($40023830);
READS
        ResultIndex:=ResultIndex+10;
      end;
end;
Results[COUNT]:=$600D0076;while true do;
end.
'''
    public=[f'dword(@GPIO{p}_BASE)' for p in 'ABC']+[f'_GPIO_PINMASK_{i}' for i in range(16)]+['_GPIO_PINMASK_LOW','_GPIO_PINMASK_HIGH','_GPIO_PINMASK_ALL']
    text=text.replace('PUBLIC_COUNT',str(PUBLIC_COUNT)).replace('PUBLIC_VALUES','\n'.join(f'Results[{i}]:={expr};' for i,expr in enumerate(public)))
    reads='\n'.join(f'Results[ResultIndex+{i+1}]:=ProbeRead(Address+{offset});' for i,offset in enumerate(OFFSETS))
    return text.replace('MASKMAX',str(len(MASKS)-1)).replace('MASKS',','.join('$'+format(m,'X') for m in MASKS)).replace('COUNT',str(COUNT)).replace('READS',reads)


def initial(case):
    seed=case['seed'];base=case['port']
    words=[0xa8000280 if seed==0 else 0xaaaaaaaa,0x5555 if seed==0 else 0xaaaa,
           0x0c0000c0 if seed==0 else 0x55555555,0 if seed==0 else 0x5555aaaa,
           0x0000a55a,0x00005aa5,0,0x12345678,0x87654321]
    return {RCC:0x00601000|((1<<((base-PORTS[0])//0x400)) if seed else 0),**{base+o:v for o,v in zip(OFFSETS,words)}}


def reference(case,legacy=False):
    data=initial(case);base=case['port'];mask=case['mask'];out=case['output']
    data[RCC]|=1<<((base-PORTS[0])//0x400)
    for bit in range(16):
        if not (mask>>bit)&1:continue
        pair=3<<(2*bit)
        data[base]=(data[base]&~pair)|((1<<(2*bit)) if out else 0)
        if out:
            data[base+4]&=~(1<<bit);data[base+8]|=pair
        if not (legacy and mask in (0xff,0xff00,0xffff)):data[base+12]&=~pair
    return data


def compile_fpc(text,target,profile,label):
    path=write(WORK/'inputs'/label/'OwnGPIOProbe.pp',text)
    backend=apc.backend();rtl=ensure_compact_rtl(backend,target.arch);out=WORK/target.name/label/profile
    cfg={'root':ROOT,'name':'OwnGPIOProbe','source':path,'output':out,'compiler':ROOT/'fpc-arm/source/compiler/ppcrossarm.exe',
        'rtl':rtl,'board':ROOT/'fpc-arm/board','unitPaths':[LIB.parent],'target':target.name}
    return out,build(cfg,profile,backend)


def observe(out,built,target,compiler,fpc=False,negative=False):
    config=native.machine(target,None if fpc else compiler);name='OwnGPIOProbe' if fpc else 'NativeGPIOProbe'
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS);cpu.ctl_set_cpu_model(config['cpuModel'])
    for address,size in config['regions']:cpu.mem_map(address,size)
    for address,size in config['ramRegions']:cpu.mem_write(address,b'\xa5'*size)
    image=(out/(name+'.bin')).read_bytes();cpu.mem_write(config['flashBase'],image)
    cpu.mem_protect(config['flashBase'],len(image)//4096*4096+4096,UC_PROT_READ|UC_PROT_EXEC)
    if fpc:
        symbols={p[2]:int(p[0],16) for line in (out/(name+'.symbols.txt')).read_text().splitlines() if len(p:=line.split())==3}
        def symbol(n):return next(v for k,v in symbols.items() if k.endswith('_$$_'+n.upper()))
    else:
        def symbol(n):return next(r['address'] for r in built['symbols'] if r['name']=='_'+n)
    results=symbol('Results');phase=None if negative else symbol('Phase')
    sp,reset=struct.unpack('<II',image[:8]);cpu.reg_write(UC_ARM_REG_SP,sp);cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    state={'phase':0,'done':False,'halted':False};trace=[];stats={'instructions':0,'minimumSp':sp};bad=[]
    registers={RCC}|{p+o for p in PORTS for o in OFFSETS}
    def finish_case():
        index=state['phase']-1
        if index<0 or negative:return
        c=CASES[index];actual={a:int.from_bytes(cpu.mem_read(a,4),'little') for a in initial(c)}
        legacy=reference(c,True);correct=reference(c)
        assert actual==(correct if fpc else legacy),(target.name,index,'register state',actual,correct,legacy)
        if actual!=correct:bad.append(dict(case=index,port=c['port'],mask=c['mask'],output=c['output'],seed=c['seed'],
            register='PUPDR',actual=actual[c['port']+12],expected=correct[c['port']+12]))
        # Every write is within the selected pin fields; never affect other GPIOs.
        part=[e for e in trace if e[0]==state['phase']]
        assert part[0][1:3]==['read',RCC] and part[1][1:3]==['write',RCC]
        if fpc:assert part[2][1:3]==['read',RCC],('missing RCC readback',index)
        evolving=initial(c)
        pairmask=sum(3<<(2*i) for i in range(16) if (c['mask']>>i)&1)
        permissions={RCC:1<<((c['port']-PORTS[0])//0x400),c['port']:pairmask,c['port']+12:pairmask}
        if c['output']:permissions.update({c['port']+4:c['mask'],c['port']+8:pairmask})
        for _,op,address,size,value in part:
            assert size==4 and address in evolving,(index,'outside selected GPIO',address,size)
            if op=='write':
                assert address in permissions and ((evolving[address]^value)&~permissions[address])==0,(index,'unselected field write',address,value)
                evolving[address]=value
            else:assert value==evolving[address],(index,'read value',address,value)
        if c['mask']==0:assert not any(e[1]=='write' and e[2]!=RCC for e in part)
    def code(uc,pc,size,user):
        stats['instructions']+=1;stats['minimumSp']=min(stats['minimumSp'],uc.reg_read(UC_ARM_REG_SP))
        if fpc and negative and pc==symbols['_haltproc']:
            state['halted']=True;uc.emu_stop()
    def memory(uc,access,address,size,value,user):
        read=access==UC_MEM_READ
        if not read and address==phase:
            if value:
                finish_case();state['phase']=value
                for a,v in initial(CASES[value-1]).items():uc.mem_write(a,struct.pack('<I',v))
            return
        if 0x40000000<=address<0x60000000 and (state['phase'] or negative):
            if read:value=int.from_bytes(uc.mem_read(address,size),'little')
            trace.append([state['phase'],'read' if read else 'write',address,size,value])
        if not read and address==results+(2 if negative else COUNT)*4 and value==MARKER:
            finish_case();state['done']=True;uc.emu_stop()
    cpu.hook_add(UC_HOOK_CODE,code);cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory)
    cpu.emu_start(reset,0,count=4000000)
    if negative:
        assert state['halted'] and not state['done'] and not trace
        assert list(struct.unpack('<2I',cpu.mem_read(results,8)))==[123,0]
    else:
        assert state['done'] and state['phase']==len(CASES),state
        expected=[*PORTS,*[1<<i for i in range(16)],0xff,0xff00,0xffff]
        assert len(expected)==PUBLIC_COUNT
        for c in CASES:
            model=reference(c,legacy=not fpc);expected.extend([model[RCC],*[model[c['port']+o] for o in OFFSETS]])
        actual=list(struct.unpack('<'+str(COUNT)+'I',cpu.mem_read(results,COUNT*4)))
        assert actual==expected,(target.name,'recorded results')
    stats['observedStackBytes']=sp-stats.pop('minimumSp')
    trace_bytes=json.dumps(trace,separators=(',',':')).encode('ascii')
    (out/'gpio-trace.json').write_bytes(trace_bytes)
    return {'execution':stats,'caseCount':0 if negative else len(CASES),'observationCount':2 if negative else COUNT,
        'gpioEvents':len(trace),'gpioTraceSha256':hashlib.sha256(trace_bytes).hexdigest(),'knownNativeDeviations':bad,
        'haltedBeforeMMIO':state['halted'] if negative else False}


def main(native_only=False):
    native.WORK=WORK/'native';text=source()
    fixture=ROOT/'tests/fixtures/GPIOConfigurationProbe.mpas';assert fixture.read_text(encoding='ascii')==text
    ns=write(WORK/'inputs/native/NativeGPIOProbe.mpas',text)
    ftext=text.replace('program NativeGPIOProbe;','program OwnGPIOProbe;{$mode objfpc}{$H-}{$R-}{$Q-} uses MikroGPIOF401;',1)
    tracked=['tests/run_gpio_library.py','tests/fixtures/GPIOConfigurationProbe.mpas','libraries/stm32/MikroGPIOF401.pas',
        'compat/armbuild.py','tests/compare_targets.py']
    report={'status':'running','nativeOnly':native_only,'hardwareTested':False,'emulator':engine_info(),
        'fpcSha256':native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
        'sourceHashes':{p:native.sizes.sha(ROOT/p) for p in tracked},'targets':{},'caseCount':len(CASES),'pinMasks':MASKS,
        'sources':{'stReference':'https://www.st.com/resource/en/reference_manual/rm0368-stm32f401xbc-and-stm32f401xde-advanced-armbased-32bit-mcus-stmicroelectronics.pdf',
            'stReadback':'https://raw.githubusercontent.com/STMicroelectronics/stm32f4xx-hal-driver/master/Inc/stm32f4xx_hal_rcc.h',
            'mikroInterface':'https://download.mikroe.com/documents/compilers/mikropascal/arm/help/gpio_library.htm'},
        'scope':'Explicit own Pascal unit for F401 A/B/C only, not automatic legacy library replacement. Uniform floating configuration fixes native bulk-mask pull omission. Register states and bus invariants, not electrical/peripheral timing or IRQ concurrency.'}
    try:
        for name in ('STM32F401CC','STM32F401RC','STM32F401RE'):
            target=TARGETS[name];compiler=native.prepare_native(target);row=report['targets'][name]={}
            for label,options in [('native',()),('native-O4-SSA',('-O11111114','-SSA')),('native-O5-SSA',('-O11111115','-SSA'))]:
                native.WORK=WORK/'native'/label;out,built=native.build_native(compiler,target,ns,[],options=options)
                data=observe(out,built,target,compiler);assert len(data['knownNativeDeviations'])==18
                row[label]={'binSha256':built['sha256'],'flashBytes':built['flashBinBytes'],
                    'staticRamBytes':built['staticRamBytes'],'compilerInputs':built['inputHashes'],**data}
            if not native_only:
                for profile in ('debug','release'):
                    out,built=compile_fpc(ftext,target,profile,'positive')
                    data=observe(out,built,target,compiler,fpc=True);assert not data['knownNativeDeviations']
                    row[profile]={'binSha256':built['sha256'],'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],**data}
                row['negative']=[]
                for address,mask in [(0,1),(PORTS[0]+1,1),(PORTS[0]+20,1),(0x40020c00,1),(0x40000000,1),
                                     (PORTS[0],0x10000),(PORTS[0],0xffff0000),(PORTS[0],0xffffffff)]:
                    for op in ('Input','Output'):
                        code=f'''program OwnGPIOProbe;{{$mode objfpc}} uses MikroGPIOF401;
var Results:array[0..2]of dword;Phase:dword;
begin Phase:=0;Results[0]:=123;GPIO_Digital_{op}(Pointer(${address:X}),${mask:X});Results[2]:=$600D0076;while true do;end.'''
                        for profile in ('debug','release'):
                            out,built=compile_fpc(code,target,profile,f'invalid-{address:X}-{mask:X}-{op}')
                            data=observe(out,built,target,compiler,fpc=True,negative=True)
                            row['negative'].append(dict(port=address,mask=mask,operation=op,profile=profile,binSha256=built['sha256'],**data))
            print(name,'GPIO input/output, native bulk-mask deviation and own unit checks pass',flush=True)
        if not native_only:
            report['wrongTargets']=[]
            for name in ('STM32G030F6','STM32F767ZI','STM32H743VI'):
                for profile in ('debug','release'):
                    try:compile_fpc('program OwnGPIOProbe;{$mode objfpc} uses MikroGPIOF401;begin end.',TARGETS[name],profile,'wrong-target')
                    except RuntimeError as exc:
                        assert 'MikroGPIOF401 requires' in str(exc),str(exc)
                        report['wrongTargets'].append(dict(target=name,profile=profile,rejected=True))
                    else:raise AssertionError('GPIO library accepted unsupported target')
        report['status']='passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/('build/gpio-library-native-oracle.json' if native_only else 'reports/gpio-library-tests.json')).write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    import sys
    main('--native-only' in sys.argv)
