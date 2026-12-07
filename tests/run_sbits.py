"""Production sbit translation: native comparison, program/unit, six CPUs D/R."""
import json
import compare_targets as native
import investigate_bits as oracle
from compat.targets import TARGETS
from compat.frontend import CompatibilityError
from emulator_version import engine_info
import apc

ROOT=native.ROOT;WORK=ROOT/'build/sbit-expression-tests'


def write(path,text):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(text.replace('\r\n','\n').replace('\n','\r\n').encode('ascii'));return path


def prepare(form):
    source=(ROOT/'tests/fixtures/SBitProbe.mpas').read_text(encoding='ascii')
    units=[];base=WORK/'inputs'/form
    if form=='unit':
        split=source.index('procedure SetPhase(');main=source.index('begin\n  SampleIndex:=0;')
        declarations=source[len('program NativeBitProbe;'):split]
        code='unit SBitUnit;\nprocedure RunProbe;\n'+declarations+'implementation\n'+source[split:main]+'procedure RunProbe;\n'+source[main:]
        code=code.removesuffix('end.\n')+'end;\nend.\n'
        units=[write(base/'SBitUnit.mpas',code)]
        source='program NativeBitProbe;uses SBitUnit;begin RunProbe;end.'
    native_source=write(base/'native/NativeBitProbe.mpas',source)
    fpc_source=write(base/'fpc/ExplicitBitPort.mpas',source.replace('program NativeBitProbe;','program ExplicitBitPort;',1))
    return native_source,fpc_source,units


def main():
    oracle.COUNT=64
    native.WORK=WORK/'native';forms={form:prepare(form) for form in ('program','unit')}
    expected=[v&1 for v in (0,1,2,3,128,255,254,127)]
    expected+= [v^1 for v in expected]
    expected += [1,0,1,0,0,1,1,1,0,1,0,0,255,0,0,42,1,2,0,1,0,19,77,1,0,254,1,1,22]
    expected += [1,0,1,0,0,0,1,0,0,1,0,1,0,1,1,2,0,0,0]
    assert len(expected)==64
    tracked=['tests/run_sbits.py','tests/test_sbits.py','tests/fixtures/SBitProbe.mpas','compat/sbits.py','compat/ram_scopes.py',
        'compat/sbit_bindings.py','compat/gpio.py','compat/frontend.py','apc.py','compat/armbuild.py',
        'tests/investigate_bits.py','tests/arm_emulator.py']
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
        'fpcSha256':native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
        'sourceHashes':{p:native.sizes.sha(ROOT/p) for p in tracked},'targets':{},'expected':expected,
        'scope':'Automatic production translation of local GPIO sbit assignments and bounded expressions. Original program and unit bodies compiled through apc.build; only program name differs for observer filenames. Native default/O5-SSA versus FPC D/R; ordered GPIO trace compared. Not full legacy projects, concurrency, clock configuration or hardware.'}
    try:
        for target in TARGETS.values():
            compiler=native.prepare_native(target);target_row=report['targets'][target.name]={}
            for form,(ns,fs,units) in forms.items():
                row=target_row[form]={};reference=None
                if target.name=='STM32G030F6' and form=='program':
                    fault=write(WORK/'inputs/native-nested-not/NativeBitProbe.mpas',ns.read_text(encoding='ascii').replace('Results[30]:=byte(InputBit);','Results[30]:=not not InputBit;'))
                    native.WORK=WORK/'native/nested-not-failure'
                    try:native.build_native(compiler,target,fault,[])
                    except RuntimeError as exc:
                        assert 'unsuported instruction :EOR' in str(exc),str(exc)
                        report['nativeNestedNotFailure']={'target':target.name,'sourceSha256':native.sizes.sha(fault),
                            'expression':'Results[30]:=not not InputBit;',
                            'diagnostic':'unsuported instruction :EOR','stage':'native linking, default options',
                            'sourceRecipe':'SBitProbe.mpas with Results[30]:=byte(InputBit); replaced by the expression above'}
                    else:raise AssertionError('Expected native G030 nested NOT link failure')
                    fault=write(WORK/'inputs/native-constant-range/NativeBitProbe.mpas',ns.read_text(encoding='ascii').replace('OutputBit:=1;','OutputBit:=$FFFFFFFF;',1))
                    native.WORK=WORK/'native/constant-range-failure'
                    try:native.build_native(compiler,target,fault,[])
                    except RuntimeError as exc:
                        assert 'Argument is out of range "4294967295" to "sbit"' in str(exc),str(exc)
                        report['nativeConstantRange']={'target':target.name,'sourceSha256':native.sizes.sha(fault),
                            'expression':'OutputBit:=$FFFFFFFF;',
                            'diagnostic':'Argument is out of range "4294967295" to "sbit"',
                            'sourceRecipe':'SBitProbe.mpas with the first OutputBit:=1; replaced by the expression above'}
                    else:raise AssertionError('Expected native sbit constant range rejection')
                    fault=write(WORK/'inputs/native-comparison-not/NativeBitProbe.mpas',ns.read_text(encoding='ascii').replace('if InputBit=0 then Results[37]','if not (InputBit<>0) then Results[37]'))
                    native.WORK=WORK/'native/comparison-not-failure'
                    try:native.build_native(compiler,target,fault,[])
                    except RuntimeError as exc:
                        assert 'unsuported instruction :EOR' in str(exc),str(exc)
                        report['nativeComparisonNotFailure']={'target':target.name,'sourceSha256':native.sizes.sha(fault),
                            'expression':'if not (InputBit<>0) then Results[37]',
                            'diagnostic':'unsuported instruction :EOR',
                            'sourceRecipe':'SBitProbe.mpas with if InputBit=0 then Results[37] replaced by the expression above'}
                    else:raise AssertionError('Expected native G030 comparison NOT link failure')
                for label,options in [('native',()),('native-O5-SSA',('-O11111115','-SSA'))]:
                    native.WORK=WORK/'native'/form/label
                    out,built=native.build_native(compiler,target,ns,units,options=options)
                    data=oracle.observe(out,built,target,compiler)
                    assert data['values']==expected,(target.name,form,label,data['values'],expected)
                    assert data['inputReads']==42,(target.name,form,label,data['inputReads'])
                    trace=oracle.normalize(data['trace'])
                    if reference is None:reference=trace
                    else:assert trace==reference,(target.name,form,label,'native optimization trace')
                    row[label]={'binSha256':built['sha256'],'flashBytes':built['flashBinBytes'],
                        'staticRamBytes':built['staticRamBytes'],'compilerInputs':built['inputHashes'],**data}
                for profile in ('debug','release'):
                    out=WORK/target.name/form/profile
                    built=apc.build(fs,units,out,profile,target=target.name)
                    data=oracle.observe(out,built,target,compiler,fpc=True)
                    assert data['values']==expected,(target.name,form,profile,data['values'],expected)
                    assert oracle.normalize(data['trace'])==reference,(target.name,form,profile,'MMIO mismatch')
                    assert (out/'generated/APCGPIO.pas').is_file()
                    row[profile]={'binSha256':built['sha256'],'flashBytes':built['flashBytes'],
                        'staticRamBytes':built['staticRamBytes'],**data}
                if form=='program':
                    for control_name,old,new in [('nestedNotControl','Results[30]:=byte(InputBit);','Results[30]:=not not InputBit;'),
                        ('negatedComparisonControl','if InputBit=0 then Results[37]','if not (InputBit<>0) then Results[37]')]:
                        control=write(WORK/'inputs'/control_name/'ExplicitBitPort.mpas',fs.read_text(encoding='ascii').replace(old,new))
                        row[control_name]={}
                        for profile in ('debug','release'):
                            out=WORK/target.name/control_name/profile
                            built=apc.build(control,[],out,profile,target=target.name)
                            data=oracle.observe(out,built,target,compiler,fpc=True)
                            assert data['values']==expected and oracle.normalize(data['trace'])==reference,(target.name,profile,control_name)
                            row[control_name][profile]={'binSha256':built['sha256'],'sourceSha256':native.sizes.sha(control),**data}
                print(target.name,form,'native default/O5-SSA and automatic D/R match',flush=True)
        # A previous success must not survive a rejected bit expression.
        bad=write(WORK/'inputs/BadSBit.mpas','program BadSBit;var B:sbit at GPIOA_IDR.1;begin B:=1;end.')
        out=WORK/'STM32F401RC/program/release';assert (out/'build-result.json').exists()
        try:apc.build(bad,[],out,'release',target='STM32F401RC')
        except CompatibilityError as exc:
            assert exc.code=='MP022' and not (out/'build-result.json').exists()
            report['staleSuccessRejected']={'code':exc.code,'line':exc.line,'column':exc.column}
        else:raise AssertionError('IDR write accepted')
        report['status']='passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/sbit-expression-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':main()
