"""Generated bounded GPIO layer: native A trace, B address model, checked failures."""
import json,re
import compare_targets as native
import investigate_bits as oracle
from compat.gpio import gpio_profile,render_gpio_unit
from compat.targets import TARGETS
from compat.rtl import ensure_compact_rtl
from compat.armbuild import build
from arm_emulator import execute_target
from emulator_version import engine_info
import apc

ROOT=native.ROOT;WORK=ROOT/'build/gpio-layer-tests'


def compile_source(text,target,profile,label,*,unit_target=None):
    inputs=WORK/'inputs'/target.name/label;inputs.mkdir(parents=True,exist_ok=True)
    source=inputs/'ExplicitBitPort.pp';source.write_bytes(text.replace('\r\n','\n').replace('\n','\r\n').encode('ascii'))
    (inputs/'APCGPIO.pas').write_bytes(render_gpio_unit(unit_target or target.name).encode('ascii'))
    backend=apc.backend();rtl=ensure_compact_rtl(backend,target.arch);out=WORK/target.name/label/profile
    cfg={'root':ROOT,'name':'ExplicitBitPort','source':source,'output':out,
         'compiler':ROOT/'fpc-arm/source/compiler/ppcrossarm.exe','rtl':rtl,
         'board':ROOT/'fpc-arm/board','unitPaths':[inputs],'target':target.name}
    result=build(cfg,profile,backend)
    return out,dict(binSha256=result['sha256'],flashBytes=result['flashBytes'],staticRamBytes=result['staticRamBytes'],
                    sourceSha256=native.sizes.sha(source),unitSha256=native.sizes.sha(inputs/'APCGPIO.pas'))


def source_with_layer(source,target,regs):
    port=oracle.explicit_port(source,target,regs).read_text(encoding='ascii')
    start=port.index('function ReadInput:');end=port.index('begin\n  SampleIndex:=0;')
    helpers=f'''function ReadInput:dword;begin Result:=APCReadGPIOBit(${regs['GPIOA_IDR']:X},1);end;
function ReadOutput:dword;begin Result:=APCReadGPIOBit(${regs['GPIOA_ODR']:X},2);end;
procedure WriteOutput(Payload:byte);begin APCWriteGPIOBit(${regs['GPIOA_ODR']:X},2,Payload);end;
'''
    return (port[:start]+helpers+port[end:]).replace('program ExplicitBitPort;',
        'program ExplicitBitPort;{$mode objfpc}{$H-}{$R-}{$Q-} uses APCGPIO;')


def observe_port(out,meta,target,compiler,regs):
    # Parameterize only register addresses in the established test observer.
    # Restore immediately; no compiler/production guard is bypassed.
    previous=oracle.addresses
    oracle.addresses=lambda c,t:regs
    try:return oracle.observe(out,meta,target,compiler,fpc=True)
    finally:oracle.addresses=previous


def main():
    baseline_path=ROOT/'reports/bit-investigation.json'
    baseline=json.loads(baseline_path.read_text(encoding='utf-8'));assert baseline['status']=='passed'
    for path,digest in baseline['sourceHashes'].items():assert native.sizes.sha(ROOT/path)==digest,path
    assert baseline['fpcSha256']==native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')
    oracle.WORK=WORK/'probe';source=oracle.prepare();native.WORK=WORK/'native-definitions'
    tracked=['tests/run_gpio.py','compat/gpio.py','tests/investigate_bits.py','tests/arm_emulator.py','compat/armbuild.py']
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
        'baselineSha256':native.sizes.sha(baseline_path),'fpcSha256':baseline['fpcSha256'],
        'sourceHashes':{p:native.sizes.sha(ROOT/p) for p in tracked},'targets':{},
        'scope':'Generated helper unit only; not automatic sbit support. Port A matches saved native trace. Ports B and F401 C use the same independent value/trace model with addresses checked against copied device definitions. Checked failures precede GPIO access. No hardware or concurrency tests.'}
    try:
        for name in baseline['targets']:
            target = TARGETS[name]
            compiler=native.prepare_native(target);device,_,_=native.native_config(target)
            defs=compiler/'Defs'/(device+'.mpas');text=defs.read_text(encoding='cp1251');p=gpio_profile(target.name)
            for name,address in p.registers.items():
                match=re.search(r'\b'+name+r'\s*:\s*dword;\s*absolute\s*(0x[0-9a-f]+)',text,re.I)
                assert match and int(match[1],16)==address,(target.name,name,address)
            row=report['targets'][target.name]={'definitionsSha256':native.sizes.sha(defs),'positive':{},'negative':[],'targetMismatch':[]}
            for port in (('A','B','C') if p.bit_band else ('A','B')):
                regs={f'GPIOA_{kind}':p.registers[f'GPIO{port}_{kind}'] for kind in ('IDR','ODR')}
                expected,trace=oracle.reference(target,regs)
                if port=='A':
                    assert expected==baseline['targets'][target.name]['default']['values']
                    assert trace==oracle.normalize(baseline['targets'][target.name]['default']['trace'])
                probe=source_with_layer(source,target,regs)
                edge=f'''program ExplicitBitPort;{{$mode objfpc}} uses APCGPIO;
var Results:array[0..45]of dword;Phase:dword;
begin Write32(dword(@Phase),99);Write32(${regs['GPIOA_ODR']:X},$A5A50001);
APCWriteGPIOBit(${regs['GPIOA_ODR']:X},15,255);
Results[0]:=Read32(${regs['GPIOA_ODR']:X});Results[1]:=APCReadGPIOBit(${regs['GPIOA_ODR']:X},15);
APCWriteGPIOBit(${regs['GPIOA_ODR']:X},0,254);
Results[2]:=Read32(${regs['GPIOA_ODR']:X});Results[3]:=APCReadGPIOBit(${regs['GPIOA_ODR']:X},0);
Results[45]:=$600D0076;while true do;end.
'''
                for profile in ('debug','release'):
                    out,meta=compile_source(probe,target,profile,port)
                    data=observe_port(out,meta,target,compiler,regs)
                    assert data['values']==expected,(target.name,port,profile,data['values'])
                    assert oracle.normalize(data['trace'])==trace,(target.name,port,profile,'trace')
                    row['positive'][port+'-'+profile]={**meta,**data}
                    out,meta=compile_source(edge,target,profile,port+'-edges')
                    data=observe_port(out,meta,target,compiler,regs)
                    assert data['values']==[0xa5a58001,1,0xa5a58000,0]+[0]*41
                    assert all(e['width']==4 for e in data['trace'])
                    row['positive'][port+'-edges-'+profile]={**meta,**data}
            bad_cases=[('read-bit16',f"Results[1]:=APCReadGPIOBit(${p.registers['GPIOA_IDR']:X},16)"),
                ('write-bit16',f"APCWriteGPIOBit(${p.registers['GPIOA_ODR']:X},16,1)"),
                ('read-misaligned',f"Results[1]:=APCReadGPIOBit(${p.registers['GPIOA_ODR']+1:X},0)"),
                ('write-input',f"APCWriteGPIOBit(${p.registers['GPIOA_IDR']:X},0,1)"),
                ('write-other-register',f"APCWriteGPIOBit(${p.registers['GPIOA_ODR']+4:X},0,1)"),
                ('read-negative-bit',f"Results[1]:=APCReadGPIOBit(${p.registers['GPIOA_IDR']:X},$FFFFFFFF)")]
            for label,call in bad_cases:
                bad='program ExplicitBitPort;{$mode objfpc} uses APCGPIO;var Results:array[0..2]of dword;begin Results[0]:=123;'+call+';Results[2]:=$600D0076;while true do;end.'
                for profile in ('debug','release'):
                    out,meta=compile_source(bad,target,profile,label)
                    values,stats=execute_target(out,'ExplicitBitPort',2,oracle.MARKER,target,halt=True)
                    assert values==[123,0] and not stats['mmio'],(target.name,label,profile,values,stats)
                    row['negative'].append({'case':label,'profile':profile,'haltedBeforeGPIOAccess':True,**meta})
            wrong='STM32F401RC' if target.name=='STM32G030F6' else 'STM32G030F6'
            for profile in ('debug','release'):
                try:compile_source('program ExplicitBitPort;{$mode objfpc} uses APCGPIO;begin end.',target,profile,'wrong-target',unit_target=wrong)
                except RuntimeError as exc:
                    assert 'APCGPIO target mismatch' in str(exc),str(exc)
                    row['targetMismatch'].append({'profile':profile,'unitTarget':wrong,'rejectedBeforeExecution':True})
                else:raise AssertionError('GPIO unit accepted for wrong target')
            print(target.name,'Verified ports ordered traces, boundary bits and 12 checked failures passed',flush=True)
        report['status']='passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/gpio-layer-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':main()
