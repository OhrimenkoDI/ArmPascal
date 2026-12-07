"""F401 GPIOC production sbit lowering, native comparison and exact bus traces."""
import json,re
import compare_targets as native
import investigate_bits as oracle
from run_sbits import write
from compat.targets import TARGETS
from compat.frontend import translate,CompatibilityError
from emulator_version import engine_info
import apc
ROOT=native.ROOT;WORK=ROOT/'build/gpioc-tests'

def main():
    oracle.COUNT=64
    expected=[v&1 for v in (0,1,2,3,128,255,254,127)]
    expected += [v^1 for v in expected]
    expected += [1,0,1,0,0,1,1,1,0,1,0,0,255,0,0,42,1,2,0,1,0,19,77,1,0,254,1,1,22]
    expected += [1,0,1,0,0,0,1,0,0,1,0,1,0,1,1,2,0,0,0]
    tracked=['tests/run_gpioc.py','tests/fixtures/SBitProbe.mpas','compat/gpio.py','compat/sbits.py','compat/ram_scopes.py','compat/sbit_bindings.py','compat/frontend.py','apc.py','tests/investigate_bits.py']
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
        'fpcSha256':native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
        'sourceHashes':{p:native.sizes.sha(ROOT/p) for p in tracked},'targets':{},'expected':expected,
        'scope':'GPIOC IDR bit1; ODR bits0,2,13,15. Program/unit native default/O4-SSA and FPC Debug/Release. Independent values and exact native trace equivalence. GPIO clock/electrical behavior not modeled.'}
    prior=oracle.addresses
    regs={'GPIOA_IDR':0x40020810,'GPIOA_ODR':0x40020814}
    oracle.addresses=lambda c,t:regs
    try:
        for target_name in ('STM32F401CC','STM32F401RC','STM32F401RE'):
            target=TARGETS[target_name];compiler=native.prepare_native(target)
            device,_,_=native.native_config(target)
            defs=compiler/'Defs'/(device+'.mpas');dt=defs.read_text(encoding='cp1251')
            for name,address in [('GPIOC_IDR',0x40020810),('GPIOC_ODR',0x40020814)]:
                m=re.search(r'\b'+name+r'\s*:\s*dword;\s*absolute\s*(0x[0-9a-f]+)',dt,re.I)
                assert m and int(m[1],16)==address
            row=report['targets'][target_name]={'definitionsSha256':native.sizes.sha(defs),'cases':{}}
            for bit in (0,2,13,15):
                source=(ROOT/'tests/fixtures/SBitProbe.mpas').read_text(encoding='ascii').replace('GPIOA_ODR.2',f'GPIOC_ODR.{bit}').replace('GPIOA_IDR.B1','GPIOC_IDR.B1')
                for form in ('program','unit'):
                    base=WORK/'inputs'/str(bit)/form;units=[];body=source
                    if form=='unit':
                        split=source.index('procedure SetPhase(');main=source.index('begin\n  SampleIndex:=0;')
                        decl=source[len('program NativeBitProbe;'):split]
                        code='unit SBitUnit;\nprocedure RunProbe;\n'+decl+'implementation\n'+source[split:main]+'procedure RunProbe;\n'+source[main:]
                        units=[write(base/'SBitUnit.mpas',code.removesuffix('end.\n')+'end;\nend.\n')]
                        body='program NativeBitProbe;uses SBitUnit;begin RunProbe;end.'
                    ns=write(base/'NativeBitProbe.mpas',body)
                    fs=write(base/'ExplicitBitPort.mpas',body.replace('program NativeBitProbe;','program ExplicitBitPort;'))
                    group=row['cases'][f'{bit}-{form}']={};trace=None
                    for label,options in [('native',()),('native-O4-SSA',('-O11111114','-SSA'))]:
                        native.WORK=WORK/'native'/str(bit)/form/label
                        out,built=native.build_native(compiler,target,ns,units,options=options)
                        data=oracle.observe(out,built,target,compiler)
                        assert data['values']==expected and data['inputReads']==42,(target_name,bit,form,label)
                        current=oracle.normalize(data['trace'])
                        if trace is None:trace=current
                        else:assert current==trace
                        group[label]={'binSha256':built['sha256'],'compilerInputs':built['inputHashes'],**data}
                    for profile in ('debug','release'):
                        out=WORK/target_name/str(bit)/form/profile
                        built=apc.build(fs,units,out,profile,target=target_name)
                        data=oracle.observe(out,built,target,compiler,fpc=True)
                        assert data['values']==expected and data['inputReads']==42
                        assert oracle.normalize(data['trace'])==trace,(target_name,bit,form,profile)
                        group[profile]={'binSha256':built['sha256'],'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],**data}
            print(target_name,'GPIOC program/unit four output bits default/O4-SSA/Debug/Release passed',flush=True)
        for target_name in ('STM32G030F6','STM32F767ZI','STM32H743VI'):
            try:translate('program P;var Led:sbit at GPIOC_ODR.13;begin Led:=1;end.',target=target_name)
            except CompatibilityError as e:assert e.code=='MP022' and 'GPIO001' in str(e)
            else:raise AssertionError('Unverified C target accepted')
        report['status']='passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:
        oracle.addresses=prior
        (ROOT/'reports/gpioc-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')

if __name__=='__main__':main()
