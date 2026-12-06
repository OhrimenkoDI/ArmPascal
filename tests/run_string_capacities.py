"""Local constant capacities, bounded arithmetic and per-module bindings."""
import json
import compare_targets as native
from run_record_strings import native_values
from arm_emulator import execute_target
from emulator_version import engine_info
from compat.targets import TARGETS
import apc

ROOT = native.ROOT
WORK = ROOT/'build/string-capacity-tests'
MARKER = 0x600D0027
EXPECTED = [32768,32769,65535,6002,9,5,9,3,65,0,9,41,5,9,9]


def main():
    source = ROOT/'tests/fixtures/StringCapacityProbe.mpas'
    units = [ROOT/'tests/fixtures/uCapacityStrings.mpas']
    report = {'status':'running', 'hardwareTested':False, 'emulator':engine_info(),
              'inputs':{p.name:native.sizes.sha(p) for p in [source,*units]}, 'targets':{},
              'scope':'Local untyped integer constants, bounded + and -, parentheses; large types measured with SizeOf only'}
    try:
        native.WORK = WORK/'native'
        for target in TARGETS.values():
            compiler = native.prepare_native(target)
            out, built = native.build_native(compiler,target,source,units,libraries=['__Lib_String.emcl'])
            values = native_values(out,built,target,compiler,source.stem,len(EXPECTED),MARKER)
            assert values == EXPECTED, (target.name,values,EXPECTED)
            row = {'nativeValues':values,'nativeBinSha256':built['sha256'],
                   'nativeInputs':built['inputHashes'],'profiles':{}}
            report['targets'][target.name] = row
            for profile in ['debug','release']:
                result_out = WORK/target.name/profile
                result = apc.build(source,units,result_out,profile,target=target.name)
                actual,stats = execute_target(result_out,source.stem,len(EXPECTED),MARKER,target)
                assert actual == values, (target.name,profile,actual,values)
                row['profiles'][profile] = {'values':actual,'binSha256':result['sha256'],
                    'flashBytes':result['flashBytes'],'staticRamBytes':result['staticRamBytes'],
                    'execution':stats}
            print(target.name,len(values),'constant capacity matches per profile',flush=True)
        report['status'] = 'passed'
    except Exception as exc:
        report['status'] = 'failed'; report['error'] = str(exc); raise
    finally:
        (ROOT/'reports/string-capacity-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__ == '__main__': main()
