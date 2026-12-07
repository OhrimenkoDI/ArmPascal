"""Automatic source-only callback lowering; native ABI remains deliberately distinct."""
import json
from pathlib import Path
import re
import compare_targets as native
from investigate_callback_abi import EXPECTED, MARKER, machine_calls
from run_record_strings import native_values
from run_record_layout import observe
from emulator_version import engine_info
from compat.frontend import CompatibilityError
from compat.targets import TARGETS
import apc

ROOT=native.ROOT
WORK=ROOT/'build/callback-source-tests'


def callback_only(source):
    text=source.read_text(encoding='ascii').replace('program CallbackABI;', 'program CallbackOnly;')
    text='\n'.join(line for line in text.splitlines() if not re.match(r'\s*Results\[(8|9|10)\] :=',line))+'\n'
    text=text.replace('array[0..16]','array[0..13]')
    text=re.sub(r'Results\[(\d+)\]',lambda m:'Results['+str(int(m[1])-3 if int(m[1])>=11 else int(m[1]))+']',text)
    result=WORK/'inputs/CallbackOnly.mpas'
    result.parent.mkdir(parents=True,exist_ok=True)
    result.write_bytes(text.replace('\n','\r\n').encode('ascii'))
    return result


def main():
    source=ROOT/'tests/fixtures/CallbackABI.mpas'
    only=callback_only(source)
    inputs=[(source,EXPECTED),(only,EXPECTED[:8]+EXPECTED[11:])]
    tracked=[Path(__file__),source,ROOT/'compat/callbacks.py',ROOT/'compat/pointers.py',
             ROOT/'tests/investigate_callback_abi.py',ROOT/'tests/run_record_layout.py',
             ROOT/'tests/run_record_strings.py']
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
        'scope':'Automatic source-only callbacks in one PROGRAM module, three Byte-returning signatures. No exported/imported callback types or external ABI bridge.',
        'sourceHashes':{str(p.relative_to(ROOT)):native.sizes.sha(p) for p in tracked},
        'fpcSha256':native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
        'callbackOnlySha256':native.sizes.sha(only),
        'datasets':{s.stem:expected for s,expected in inputs},'targets':{}}
    try:
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target)
            row=report['targets'][target.name]={}
            for probe,expected in inputs:
                dataset=row[probe.stem]={'profiles':{}}
                try:
                    out,built=native.build_native(compiler,target,probe,[])
                    values=native_values(out,built,target,compiler,probe.stem,len(expected),MARKER)
                    assert values==expected,(target.name,probe.stem,'native',values)
                    dataset['native']={'status':'passed','values':values,'binSha256':built['sha256'],
                                       'inputs':built['inputHashes']}
                except (RuntimeError,AssertionError) as exc:
                    if probe==source:raise
                    # The legacy USB source documents callback-only dead stripping.
                    # Record the observed failure without assuming it occurs here.
                    dataset['native']={'status':'failed','error':str(exc)[-2400:]}
                for profile in ['debug','release']:
                    out=WORK/target.name/probe.stem/profile
                    built=apc.build(probe,[],out,profile,target=target.name)
                    values,stats=observe(out,probe.stem,len(expected),MARKER,target)
                    assert values==expected,(target.name,probe.stem,profile,values)
                    calls=machine_calls(out,built,target,probe.stem)
                    assert not stats['unalignedRamAccesses']
                    dataset['profiles'][profile]={'values':values,'execution':stats,'calls':calls,
                        'binSha256':built['sha256'],'flashBytes':built['flashBytes'],
                        'staticRamBytes':built['staticRamBytes']}
                print(target.name,probe.stem,'automatic callback execution passed; native',dataset['native']['status'],flush=True)
        bad=WORK/'inputs/CallbackBad.mpas'
        text=source.read_text(encoding='ascii').replace('program CallbackABI;','program CallbackBad;').replace('n : byte','n : word')
        bad.write_bytes(text.replace('\n','\r\n').encode('ascii'))
        out=WORK/'STM32G030F6'/source.stem/'debug'
        assert (out/'build-result.json').exists()
        try:apc.build(bad,[],out,'debug')
        except CompatibilityError as exc:
            assert exc.code=='MP018' and exc.line==4,(exc.code,exc.line)
            assert not (out/'build-result.json').exists()
            report['negative']={'code':exc.code,'line':exc.line,'staleMarkerRemoved':True}
        else:raise AssertionError('Unverified callback signature accepted')
        wrong=WORK/'inputs/CallbackWrongTarget.mpas'
        text=source.read_text(encoding='ascii').replace('program CallbackABI;','program CallbackWrongTarget;')
        text=text.replace('function InitValue(p : ^byte; n : byte)',
                          'function InitValue(p : ^byte; n : word)')
        wrong.write_bytes(text.replace('\n','\r\n').encode('ascii'))
        try:apc.build(wrong,[],WORK/'wrong-target','release')
        except RuntimeError as exc:
            assert 'Incompatible types' in str(exc),str(exc)
            assert str(wrong) in str(exc),str(exc)
            assert not (WORK/'wrong-target/build-result.json').exists()
            report['wrongTarget']={'rejected':True,'diagnostic':str(exc)[-2400:]}
        else:raise AssertionError('Callback target with Word parameter accepted for Byte signature')
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc)
        raise
    finally:
        (ROOT/'reports/callback-source-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':main()
