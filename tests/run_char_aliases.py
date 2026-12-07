"""Named Char buffers with retained nonzero lower bounds, records and VAR calls."""
import json
import compare_targets as native
from run_record_strings import native_values
from arm_emulator import execute_target
from emulator_version import engine_info
from compat.targets import TARGETS
import apc

ROOT=native.ROOT
WORK=ROOT/'build/char-alias-tests'
EXPECTED=[8,8,16,4,4,1,10,12,2,65,66,0,90,71,2,7,0,55,7,49,55,0,3,88,90,0,2,85,86,0,2,52,4,50,2,88,0,65535]
MARKER=0x600D004E


def main():
    source=ROOT/'tests/fixtures/CharAliasProbe.mpas';units=[ROOT/'tests/fixtures/uCharAliasTypes.mpas']
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'inputs':{p.name:native.sizes.sha(p) for p in [source,*units]},'targets':{},
            'scope':'Named/chained Char arrays, nonzero lower bounds including 32768, record fields, typed VAR parameters across units, fixed-string conversions and concat. No general implicit Char arithmetic.'}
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
                values,stats=execute_target(out,source.stem,len(EXPECTED),MARKER,target)
                assert values==EXPECTED,(target.name,profile,values,EXPECTED)
                row['profiles'][profile]={'values':values,'binSha256':built['sha256'],'flashBytes':built['flashBytes'],
                                         'staticRamBytes':built['staticRamBytes'],'execution':stats}
            print(target.name,len(EXPECTED),'Char alias/range/record observations matched per profile',flush=True)
        report['differentType']=[]
        target=TARGETS['STM32G030F6'];compiler=native.prepare_native(target)
        for label,bounds in [('lower','0..6'),('capacity','1..8')]:
            mismatch=WORK/'inputs'/('CharMismatch'+label+'.mpas');mismatch.parent.mkdir(parents=True,exist_ok=True)
            text=(f'program {mismatch.stem};uses uCharAliasTypes;\n'
                  f'type Wrong=array[{bounds}]of char;var Results:array[0..1]of dword;MismatchBuffer:Wrong;\n'
                  f'begin Results[0]:=NamedSize(MismatchBuffer);Results[1]:=0x{MARKER:08X};while True do;end.\n')
            mismatch.write_bytes(text.replace('\n','\r\n').encode('ascii'))
            out,built=native.build_native(compiler,target,mismatch,units,libraries=['__Lib_String.emcl'])
            assert native_values(out,built,target,compiler,mismatch.stem,1,MARKER)==[8]
            output=WORK/'mismatch'/label
            try:apc.build(mismatch,units,output,'release')
            except RuntimeError as exc:
                assert 'exactly' in str(exc),str(exc)
                assert not (output/'build-result.json').exists()
                report['differentType'].append({'callerBounds':bounds,'parameterBounds':'1..7',
                    'nativeSizeOf':8,'compatible':'rejected by FPC fixed VAR type check','diagnostic':str(exc)})
            else:raise AssertionError('Mismatched Char alias argument unexpectedly accepted: '+label)
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/char-alias-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
