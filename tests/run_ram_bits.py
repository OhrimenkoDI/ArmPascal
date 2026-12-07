"""Production RAM bit lowering versus native ARM, with explicit RAM bus audit."""
import json,struct
import compare_targets as native
import investigate_bits as oracle
from compat.targets import TARGETS
from emulator_version import engine_info
import apc
from compat.ram_bits import render_ram_bits_unit
from compat.rtl import ensure_compact_rtl
from compat.armbuild import build as build_arm
from arm_emulator import execute_target
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS,UC_HOOK_MEM_READ,UC_HOOK_MEM_WRITE,UC_HOOK_CODE,UC_MEM_READ,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_XPSR,UC_ARM_REG_PC

ROOT=native.ROOT;WORK=ROOT/'build/ram-bit-tests';COUNT=251
WIDTHS={'V8':1,'V16':2,'V32':4,'Signed16':2,'Signed32':4}


def expected_values():
    result=[]
    for payload in [0,1,2,3,128,255,254,127]:
        for width,initial,signed in [(8,0xa5,False),(16,0xa55a,False),(32,0xa55a5aa5,False),(16,0xa55a,True),(32,0xa55a5aa5,True)]:
            v=(initial&~1)|(payload&1)
            w=(v&~(1<<(width-1)))|(((payload&1)^1)<<(width-1))
            def widen(x):return (x-(1<<width) if signed and x&(1<<(width-1)) else x)&0xffffffff
            result += [initial&1,(initial>>(width-1))&1,widen(v),widen(w),(w>>(width-1))&1,255-(payload&1)]
    return result+[0x1800000,0xffff8000,1,1,1,0x1800000,0,128,7,2,201]


def observe_ram(out,built,target,compiler,fpc=False):
    """Independent RAM audit, using the same documented alias model as oracle.

    Logs exact source objects by symbol, never assumes identical link addresses.
    Scalar normal accesses may be optimized; only alias accesses compare exactly.
    """
    config=native.machine(target,None if fpc else compiler)
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS);cpu.ctl_set_cpu_model(config['cpuModel'])
    for address,size in config['regions']:cpu.mem_map(address,size)
    for address,size in config['ramRegions']:cpu.mem_write(address,b'\xa5'*size)
    band=target.cpu=='cortex-m4'
    if band:
        cpu.mem_map(0x22000000,0x2000000);cpu.mem_map(0x42000000,0x2000000)
    name='ExplicitBitPort' if fpc else 'NativeBitProbe'
    image=(out/(name+'.bin')).read_bytes();cpu.mem_write(config['flashBase'],image)
    cpu.mem_protect(config['flashBase'],len(image)//4096*4096+4096,UC_PROT_READ|UC_PROT_EXEC)
    if fpc:
        symbols={p[2]:int(p[0],16) for line in (out/(name+'.symbols.txt')).read_text().splitlines() if len(p:=line.split())==3}
        def symbol(name):return next(v for k,v in symbols.items() if k.endswith('_$$_'+name.upper()))
    else:
        def symbol(name):return next(r['address'] for r in built['symbols'] if r['name']=='_'+name)
    variables={name:symbol(name) for name in WIDTHS}
    result=symbol('Results');phase=symbol('Phase');regs=oracle.addresses(compiler,target)
    sp,reset=struct.unpack('<II',image[:8]);cpu.reg_write(UC_ARM_REG_SP,sp);cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    state={'phase':0,'inputReads':0,'done':False};trace=[];gpio=[];execution={'instructions':0,'minimumSp':sp}
    def code(uc,pc,size,user):
        execution['instructions']+=1;execution['minimumSp']=min(execution['minimumSp'],uc.reg_read(UC_ARM_REG_SP))
    def memory(uc,access,address,size,value,user):
        read=access==UC_MEM_READ
        if not read and address==phase:state['phase']=value
        original_address=address;bit=None;mechanism='storage'
        if band and (0x22000000<=address<0x24000000 or 0x42000000<=address<0x44000000):
            assert size in (1,2,4) and address%4==0
            if address>=0x40000000:assert size==4
            alias_base=0x22000000 if address<0x40000000 else 0x42000000
            data_base=0x20000000 if address<0x40000000 else 0x40000000
            offset=address-alias_base;address=data_base+(offset>>5);bit=(offset>>2)&7;mechanism='bit-band'
            if read:
                if address==regs['GPIOA_IDR']:
                    uc.mem_write(address,struct.pack('<I',0x5a5a0000|((state['inputReads']&1)<<1)));state['inputReads']+=1
                value=(uc.mem_read(address,1)[0]>>bit)&1
                uc.mem_write(original_address,value.to_bytes(size,'little'))
            else:
                prior=uc.mem_read(address,1)[0]
                uc.mem_write(address,bytes([(prior&~(1<<bit))|((value&1)<<bit)]))
        elif read:
            if address==regs['GPIOA_IDR']:
                uc.mem_write(address,struct.pack('<I',0x5a5a0000|((state['inputReads']&1)<<1)));state['inputReads']+=1
            value=int.from_bytes(uc.mem_read(address,size),'little')
        gpio_address=address&~3 if mechanism=='bit-band' else address
        if gpio_address in regs.values():
            gpio.append(dict(phase=state['phase'],access='read' if read else 'write',
                register=next(k for k,v in regs.items() if v==gpio_address),width=size,value=value,
                address=original_address,mechanism='bit-band' if mechanism=='bit-band' else 'register',
                bit=None if bit is None else bit+(address&3)*8))
        owner=next((name for name,base in variables.items() if base<=address<base+WIDTHS[name]),None)
        if owner and state['phase']>=100:
            offset=address-variables[owner]
            if mechanism=='storage':assert size==WIDTHS[owner] and offset==0,(target.name,owner,size,offset)
            trace.append(dict(phase=state['phase'],variable=owner,access='read' if read else 'write',width=size,
                bit=None if bit is None else bit+offset*8,value=value,mechanism=mechanism))
        if not read and address==result+COUNT*4 and value==oracle.MARKER:state['done']=True;uc.emu_stop()
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory);cpu.hook_add(UC_HOOK_CODE,code)
    cpu.emu_start(reset,0,count=1000000);assert state['done'],state
    execution['observedStackBytes']=sp-execution.pop('minimumSp')
    return dict(values=list(struct.unpack('<'+str(COUNT)+'I',cpu.mem_read(result,COUNT*4))),ramTrace=trace,execution=execution,trace=gpio,inputReads=state['inputReads'],addresses=regs)


def compile_helper(text,target,profile,label,unit_target=None):
    inputs=WORK/'helper-inputs'/target.name/label;inputs.mkdir(parents=True,exist_ok=True)
    source=inputs/'ExplicitBitPort.pp';source.write_bytes(text.replace('\n','\r\n').encode('ascii'))
    unit=inputs/'APCRAMBits.pas';unit.write_bytes(render_ram_bits_unit(unit_target or target.name).encode('ascii'))
    backend=apc.backend();rtl=ensure_compact_rtl(backend,target.arch);out=WORK/'helper-checks'/target.name/label/profile
    cfg={'root':ROOT,'name':'ExplicitBitPort','source':source,'output':out,
        'compiler':ROOT/'fpc-arm/source/compiler/ppcrossarm.exe','rtl':rtl,'board':ROOT/'fpc-arm/board',
        'unitPaths':[inputs],'target':target.name}
    built=build_arm(cfg,profile,backend)
    return out,dict(binSha256=built['sha256'],sourceSha256=native.sizes.sha(source),unitSha256=native.sizes.sha(unit))


def check_helpers(target):
    result={'invalidAccess':[],'targetMismatch':[]}
    base=target.ram_base;top=target.stack_top
    cases=[('zero-width',base,0,0),('wide-width',base,64,0),('index-at-width',base,8,8),
        ('negative-index',base,32,0xffffffff),('below-ram',base-4,32,0),('above-ram',top,8,0),
        ('cross-end',top-1,32,0),('misaligned',base+1,16,0)]
    for label,address,width,bit in cases:
        for operation in ('read','write'):
            call=(f'Results[1]:=APCReadRAMBit(${address:X},{width},${bit:X})' if operation=='read'
                else f'APCWriteRAMBit(${address:X},{width},${bit:X},1)')
            source='program ExplicitBitPort;{$mode objfpc} uses APCRAMBits;var Results:array[0..2]of dword;begin Results[0]:=123;'+call+';Results[2]:=$600D0076;while true do;end.'
            for profile in ('debug','release'):
                out,meta=compile_helper(source,target,profile,label+'-'+operation)
                values,stats=execute_target(out,'ExplicitBitPort',2,oracle.MARKER,target,halt=True)
                assert values==[123,0] and not stats['mmio']
                result['invalidAccess'].append(dict(case=label,operation=operation,profile=profile,halted=True,**meta))
    wrong='STM32F401RC' if target.name=='STM32G030F6' else 'STM32G030F6'
    for profile in ('debug','release'):
        try:compile_helper('program ExplicitBitPort;{$mode objfpc} uses APCRAMBits;begin end.',target,profile,'wrong-target',wrong)
        except RuntimeError as exc:
            assert 'APCRAMBits target mismatch' in str(exc)
            result['targetMismatch'].append(dict(profile=profile,unitTarget=wrong,rejected=True))
        else:raise AssertionError('RAM helper accepted wrong target')
    return result


def main(native_only=False):
    oracle.COUNT=COUNT
    src=ROOT/'tests/fixtures/RAMBitProbe.mpas';text=src.read_text(encoding='ascii')
    inputs=WORK/'inputs';inputs.mkdir(parents=True,exist_ok=True)
    ns=inputs/'NativeBitProbe.mpas';ns.write_bytes(src.read_bytes())
    fs=inputs/'ExplicitBitPort.mpas';fs.write_bytes(text.replace('program NativeBitProbe;','program ExplicitBitPort;',1).replace('\n','\r\n').encode('ascii'))
    unit_text=text.replace('program NativeBitProbe;','unit RAMProbeUnit;procedure RunProbe;',1)
    unit_text=unit_text.replace('procedure SetPhase(', 'implementation\nprocedure SetPhase(',1)
    unit_text=unit_text.replace('begin SampleIndex:=0;', 'procedure RunProbe;\nbegin SampleIndex:=0;',1)
    assert unit_text.rstrip().endswith('end.')
    unit_text=unit_text.rstrip()[:-4]+'end;\nend.\n'
    unit=inputs/'RAMProbeUnit.mpas';unit.write_bytes(unit_text.replace('\n','\r\n').encode('ascii'))
    nunit=inputs/'unit-native/NativeBitProbe.mpas';nunit.parent.mkdir(exist_ok=True)
    nunit.write_bytes(b'program NativeBitProbe;uses RAMProbeUnit;begin RunProbe;end.\r\n')
    funit=inputs/'unit-fpc/ExplicitBitPort.mpas';funit.parent.mkdir(exist_ok=True)
    funit.write_bytes(b'program ExplicitBitPort;uses RAMProbeUnit;begin RunProbe;end.\r\n')
    native.WORK=WORK/'native';expected=expected_values();assert len(expected)==COUNT
    tracked=['tests/run_ram_bits.py','tests/fixtures/RAMBitProbe.mpas','compat/sbits.py','compat/ram_scopes.py','compat/ram_bits.py',
        'tests/test_ram_bits.py','tests/arm_emulator.py','compat/armbuild.py','compat/frontend.py','compat/sbit_bindings.py','compat/gpio.py','apc.py','tests/investigate_bits.py']
    report={'status':'running','hardwareTested':False,'nativeOnly':native_only,'emulator':engine_info(),
        'fpcSha256':native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
        'sourceHashes':{p:native.sizes.sha(ROOT/p) for p in tracked},'targets':{},'expected':expected,
        'scope':'Direct RAM bit reads/writes; Byte/Word/DWord/Integer/LongInt; low/high/sign bits, 23/24, runtime LSB values. Module storage only; locals/parameters rejected. F401 retains SRAM bit-band; non-M4 uses original object access width. RAM scalar optimizations may differ. No hardware/interruption timing test.'}
    try:
        for target in TARGETS.values():
            compiler=native.prepare_native(target);row=report['targets'][target.name]={};trace=None;ram_trace=None
            jobs=[('native',(),False),('native-O5-SSA',('-O11111115','-SSA'),False),
                ('native-unit',(),True),('native-unit-O5-SSA',('-O11111115','-SSA'),True)]
            if not native_only:jobs += [('debug',None,False),('release',None,False),('unit-debug',None,True),('unit-release',None,True)]
            for label,options,unit_form in jobs:
                fpc=options is None
                units=[unit] if unit_form else []
                if fpc:
                    out=WORK/target.name/label
                    built=apc.build(funit if unit_form else fs,units,out,label.removeprefix('unit-'),target=target.name)
                else:
                    native.WORK=WORK/'native'/label
                    out,built=native.build_native(compiler,target,nunit if unit_form else ns,units,options=options)
                data=observe_ram(out,built,target,compiler,fpc=fpc)
                assert data['values']==expected,(target.name,label,[(i,a,b) for i,(a,b) in enumerate(zip(data['values'],expected)) if a!=b])
                audit={'ramTrace':data.pop('ramTrace')}
                normalized=oracle.normalize(data['trace'])
                if trace is None:trace=normalized
                else:assert normalized==trace,(target.name,label,'GPIO trace')
                aliases=[{k:v for k,v in e.items() if k!='width'} for e in audit['ramTrace'] if e['mechanism']=='bit-band']
                if target.cpu=='cortex-m4':
                    assert aliases
                    if ram_trace is None:ram_trace=aliases
                    else:assert aliases==ram_trace,(target.name,label,'SRAM bit-band trace',aliases,ram_trace)
                else:assert not aliases
                row[label]={'binSha256':built['sha256'],'flashBytes':built['flashBytes' if fpc else 'flashBinBytes'],
                    'staticRamBytes':built['staticRamBytes'],**data,'ramAudit':audit}
                if not fpc:row[label]['compilerInputs']=built['inputHashes']
            if not native_only:row['helperChecks']=check_helpers(target)
            print(target.name,'RAM widths, boundary bits, atomic alias semantics, GPIO trace and checked failures pass',flush=True)
        report['status']='passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/('build/ram-bit-native-oracle.json' if native_only else 'reports/ram-bit-tests.json')).write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    import sys
    main('--native-only' in sys.argv)
