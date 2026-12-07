"""Scalar capacity arrays and fixed VAR parameters across units and CPU targets."""
import json
import compare_targets as native
from run_record_strings import native_values
from arm_emulator import execute_target
from emulator_version import engine_info
from compat.targets import TARGETS
import apc

ROOT=native.ROOT
WORK=ROOT/'build/scalar-array-tests'
EXPECTED=[3,6,8,4,3,12,2,8,6,3,7,9,15,9,65792,65535,0xECE8ECE0,1111,65792,2,4,4,2]
MARKER=0x600D0047


def main():
    source=ROOT/'tests/fixtures/ScalarArrayProbe.mpas'
    units=[ROOT/'tests/fixtures/uScalarArrayHelpers.mpas']
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'inputSha256':{p.name:native.sizes.sha(p) for p in [source,*units]},'targets':{},
            'scope':'Fixed scalar capacity arrays and VAR array parameters; byte/word/dword/integer, aliases, fields, constants and cross-unit mutation.'}
    try:
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target)
            out,built=native.build_native(compiler,target,source,units,libraries=['__Lib_String.emcl'])
            values=native_values(out,built,target,compiler,source.stem,len(EXPECTED),MARKER)
            assert values==EXPECTED,(target.name,values,EXPECTED)
            row={'nativeValues':values,'nativeInputs':built['inputHashes'],'nativeBinSha256':built['sha256'],
                 'nativeFlashBytes':built['flashBinBytes'],'nativeStaticRamBytes':built['staticRamBytes'],'profiles':{}}
            report['targets'][target.name]=row
            for profile in ['debug','release']:
                out=WORK/target.name/profile
                built=apc.build(source,units,out,profile,target=target.name)
                actual,stats=execute_target(out,source.stem,len(EXPECTED),MARKER,target)
                assert actual==values,(target.name,profile,actual,values)
                row['profiles'][profile]={'values':actual,'binSha256':built['sha256'],'flashBytes':built['flashBytes'],
                                         'staticRamBytes':built['staticRamBytes'],'execution':stats}
            print(target.name,'23 scalar array observations passed per profile',flush=True)
        report['differentCapacity']=[]
        target=TARGETS['STM32G030F6'];compiler=native.prepare_native(target)
        for capacity in [2,4]:
            mismatch=WORK/'inputs'/f'ArrayMismatch{capacity}.mpas'
            mismatch.parent.mkdir(parents=True,exist_ok=True)
            text=(f'program {mismatch.stem};uses uScalarArrayHelpers;\n'
                  f'var Results:array[0..1]of dword;Values:array[{capacity}]of byte;\n'
                  f'begin Results[0]:=SizeBytes(Values);Results[1]:=0x{MARKER:08X};while True do;end.\n')
            mismatch.write_bytes(text.replace('\n','\r\n').encode('ascii'))
            out,built=native.build_native(compiler,target,mismatch,units)
            assert native_values(out,built,target,compiler,mismatch.stem,1,MARKER)==[3]
            output=WORK/'mismatch'/str(capacity)
            try:apc.build(mismatch,units,output,'release',target=target.name)
            except RuntimeError as exc:
                assert 'exactly' in str(exc),str(exc)
                assert not (output/'build-result.json').exists()
                report['differentCapacity'].append({'callerCapacity':capacity,'parameterCapacity':3,
                    'nativeSizeOf':3,'compatible':'rejected by FPC fixed VAR type check','diagnostic':str(exc)})
            else:raise AssertionError('Mismatched fixed scalar array accepted')
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/scalar-array-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
