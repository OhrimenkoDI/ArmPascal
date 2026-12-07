"""Explicit owned unit import through production apc.build; original bodies retained."""
import json
import run_gpio_library as gpio
import compare_targets as native
from compat.targets import TARGETS
from compat.frontend import CompatibilityError
from emulator_version import engine_info
import apc

ROOT=native.ROOT;WORK=ROOT/'build/runtime-library-tests'


def main():
    text=(ROOT/'tests/fixtures/GPIOConfigurationProbe.mpas').read_text(encoding='ascii')
    program=gpio.write(WORK/'inputs/program/OwnGPIOProbe.mpas',text.replace('program NativeGPIOProbe;','program OwnGPIOProbe;',1))
    unit_text=text.replace('program NativeGPIOProbe;','unit GPIOConfigUnit;procedure RunProbe;',1)
    unit_text=unit_text.replace('procedure SetPhase(','implementation\nprocedure SetPhase(',1)
    unit_text=unit_text.replace('begin\nPhase:=0;','procedure RunProbe;\nbegin\nPhase:=0;',1)
    unit_text=unit_text.rstrip()[:-4]+'end;\nend.\n'
    unit=gpio.write(WORK/'inputs/unit/GPIOConfigUnit.mpas',unit_text)
    caller=gpio.write(WORK/'inputs/unit/OwnGPIOProbe.mpas','program OwnGPIOProbe;uses GPIOConfigUnit;begin RunProbe;end.')
    tracked=['tests/run_runtime_libraries.py','tests/test_runtime_libraries.py','tests/run_gpio_library.py',
        'tests/fixtures/GPIOConfigurationProbe.mpas','libraries/stm32/MikroGPIOF401.pas',
        'compat/libraries.py','compat/frontend.py','apc.py','compat/armbuild.py','examples/LegacyGPIOF401/LegacyGPIOF401.mpas']
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
        'fpcSha256':native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
        'sourceHashes':{p:native.sizes.sha(ROOT/p) for p in tracked},'targets':{},'rejections':[],
        'scope':'Explicit --library gpio-f401 in production legacy build; source call bodies unchanged. Program/unit, exact source maps, library copy/hash, name conflicts and stale marker rejection. No .emcl resolver or complete legacy project claim.'}
    try:
        for name in ('STM32F401CC','STM32F401RC','STM32F401RE'):
            target=TARGETS[name];row=report['targets'][name]={}
            for form,entry,units in [('program',program,[]),('unit',caller,[unit])]:
                group=row[form]={}
                for profile in ('debug','release'):
                    out=WORK/name/form/profile
                    built=apc.build(entry,units,out,profile,target=name,libraries=['gpio-f401'])
                    meta=built['runtimeLibraries'];assert len(meta)==1 and meta[0]['id']=='gpio-f401'
                    assert meta[0]['sha256']==native.sizes.sha(gpio.LIB)
                    assert (out/'generated/MikroGPIOF401.pas').read_bytes()==gpio.LIB.read_bytes()
                    assert len(list((out/'generated').glob('MikroGPIOF401.pas')))==1
                    data=gpio.observe(out,built,target,None,fpc=True)
                    assert not data['knownNativeDeviations']
                    group[profile]={'binSha256':built['sha256'],'flashBytes':built['flashBytes'],
                        'staticRamBytes':built['staticRamBytes'],'runtimeLibraries':meta,**data}
            print(name,'explicit library import, original call body, program/unit D/R passed',flush=True)
        # A failed reconfiguration must invalidate a previous successful build.
        out=WORK/'STM32F401RC/program/release'
        assert (out/'build-result.json').is_file()
        try:apc.build(program,[],out,'release',target='STM32F401RC',libraries=['missing'])
        except ValueError as exc:assert 'LIB001' in str(exc)
        else:raise AssertionError('Unknown library accepted')
        assert not (out/'build-result.json').exists()
        report['rejections'].append({'case':'unknown-library-after-success','staleMarkerRemoved':True})
        for target in ('STM32G030F6','STM32F767ZI','STM32H743VI'):
            try:apc.build(program,[],WORK/'unsupported'/target,'release',target=target,libraries=['gpio-f401'])
            except ValueError as exc:assert 'LIB001' in str(exc)
            else:raise AssertionError('Wrong CPU accepted')
            report['rejections'].append({'case':'unsupported-cpu','target':target,'beforeCompiler':True})
        # Conflicts in other units are validated before any generated Pascal is written.
        shadow=gpio.write(WORK/'inputs/shadow/Shadow.mpas','unit Shadow;var GPIOA_BASE:dword;implementation end.')
        for sources in ([shadow],[unit,shadow]):
            out=WORK/'conflict'/str(len(sources))
            try:apc.build(caller,sources,out,'release',target='STM32F401RC',libraries=['gpio-f401'])
            except CompatibilityError as exc:assert exc.code=='MP023' and exc.line==1
            else:raise AssertionError('Library shadowing accepted')
            assert not (out/'generated').exists() and not (out/'build-result.json').exists()
            report['rejections'].append({'case':'unit-shadow','sourceCount':len(sources),'beforeOutput':True})
        out=WORK/'not-selected'
        try:apc.build(program,[],out,'release',target='STM32F401RC')
        except RuntimeError as exc:assert 'Identifier not found' in str(exc) and 'GPIO' in str(exc)
        else:raise AssertionError('Library silently selected')
        assert not (out/'generated/MikroGPIOF401.pas').exists() and not (out/'build-result.json').exists()
        report['rejections'].append({'case':'not-selected','notAutomaticallyEnabled':True})
        # Exercise the user-facing CLI with ordinary legacy calls and named masks.
        cli=ROOT/'examples/LegacyGPIOF401/LegacyGPIOF401.mpas'
        out=WORK/'cli'
        assert apc.main(['build',str(cli),'--target','STM32F401RC','--profile','release','--output',str(out),'--library','gpio-f401'])==0
        report['cliSmoke']={'buildResultSha256':native.sizes.sha(out/'build-result.json'),'compiled':True,'executed':False}
        report['status']='passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/runtime-library-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':main()
