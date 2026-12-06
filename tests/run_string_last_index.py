"""Unsigned Length(s)-1 including empty strings and guarded loop bounds."""
import json
import compare_targets as native
from run_record_strings import native_values
from arm_emulator import execute_target
from emulator_version import engine_info
from compat.targets import TARGETS
import apc

ROOT = native.ROOT
WORK = ROOT/'build/string-last-index-tests'
MARKER = 0x600D0028
EXPECTED = [0xffffffff,4,0,1,0,0,2,3,300,2]


def main():
    source = ROOT/'tests/fixtures/StringLastIndexProbe.mpas'
    report = {'status':'running','hardwareTested':False,'emulator':engine_info(),
              'probeSha256':native.sizes.sha(source),'targets':{},
              'scope':'Exact Length(s)-1 form only; guarded loops with bounds representable by their index type'}
    try:
        native.WORK = WORK/'native'
        for target in TARGETS.values():
            compiler = native.prepare_native(target)
            out,built = native.build_native(compiler,target,source,[],libraries=['__Lib_String.emcl'])
            values = native_values(out,built,target,compiler,source.stem,len(EXPECTED),MARKER)
            assert values == EXPECTED,(target.name,values,EXPECTED)
            row = {'nativeValues':values,'nativeBinSha256':built['sha256'],
                   'nativeInputs':built['inputHashes'],'profiles':{}}
            report['targets'][target.name] = row
            for profile in ['debug','release']:
                result_out = WORK/target.name/profile
                result = apc.build(source,[],result_out,profile,target=target.name)
                actual,stats = execute_target(result_out,source.stem,len(EXPECTED),MARKER,target)
                assert actual == values,(target.name,profile,actual,values)
                row['profiles'][profile] = {'values':actual,'binSha256':result['sha256'],
                    'flashBytes':result['flashBytes'],'staticRamBytes':result['staticRamBytes'],
                    'execution':stats}
            print(target.name,len(values),'unsigned last-index matches per profile',flush=True)
        report['status'] = 'passed'
    except Exception as exc:
        report['status'] = 'failed'; report['error'] = str(exc); raise
    finally:
        (ROOT/'reports/string-last-index-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__ == '__main__': main()
