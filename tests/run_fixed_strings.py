"""Fixed VAR string[N] parameter semantics across modules and ARM targets."""
import json
import sys
import compare_targets as native
from run_record_strings import native_values
from arm_emulator import execute_target
from emulator_version import engine_info
from compat.targets import TARGETS
import apc

ROOT = native.ROOT
WORK = ROOT/'build/fixed-string-tests'
MARKER = 0x600D0026
EXPECTED = [9,1,3,65,0,77,8,49,56,0,90,9,1,8,301,300,90,0]


def main():
    native_only = '--native-only' in sys.argv
    source = ROOT/'tests/fixtures/FixedStringProbe.mpas'
    units = [ROOT/'tests/fixtures/uFixedStrings.mpas']
    report = {'status':'running', 'hardwareTested':False, 'nativeOnly':native_only,
              'emulator':engine_info(), 'inputs':{p.name:native.sizes.sha(p) for p in [source,*units]},
              'targets':{}, 'scope':'Fixed var string[N] parameters with same-capacity callers; cross-unit and open forwarding'}
    try:
        native.WORK = WORK/'native'
        for target in TARGETS.values():
            compiler = native.prepare_native(target)
            out, built = native.build_native(compiler, target, source, units, libraries=['__Lib_String.emcl'])
            values = native_values(out, built, target, compiler, source.stem, len(EXPECTED), MARKER)
            assert values == EXPECTED, (target.name, values, EXPECTED)
            row = {'nativeValues':values, 'nativeBinSha256':built['sha256'],
                   'nativeInputs':built['inputHashes'], 'profiles':{}}
            report['targets'][target.name] = row
            for profile in ([] if native_only else ['debug','release']):
                result_out = WORK/target.name/profile
                result = apc.build(source, units, result_out, profile, target=target.name)
                actual, stats = execute_target(result_out, source.stem, len(EXPECTED), MARKER, target)
                assert actual == values, (target.name, profile, actual, values)
                row['profiles'][profile] = {'values':actual, 'binSha256':result['sha256'],
                    'flashBytes':result['flashBytes'], 'staticRamBytes':result['staticRamBytes'],
                    'execution':stats}
            print(target.name, len(values), 'fixed parameter matches', 'native only' if native_only else 'both profiles', flush=True)
        if not native_only:
            report['differentCapacity'] = []
            target = TARGETS['STM32G030F6']
            compiler = native.prepare_native(target)
            for capacity in [4,12]:
                mismatch = WORK/'inputs'/('FixedMismatch'+str(capacity)+'.mpas')
                mismatch.parent.mkdir(parents=True,exist_ok=True)
                text = (f'program {mismatch.stem}; uses uFixedStrings;\n'
                        f'var Results:array[0..1]of dword; Text:string[{capacity}];\n'
                        f'begin Results[0]:=FixedSize(Text); Results[1]:=0x{MARKER:08X}; while True do; end.\n')
                mismatch.write_bytes(text.replace('\n','\r\n').encode('ascii'))
                out, built = native.build_native(compiler,target,mismatch,units)
                values = native_values(out,built,target,compiler,mismatch.stem,1,MARKER)
                assert values == [9], (capacity, values)
                output = WORK/'mismatch'/str(capacity)
                try: apc.build(mismatch,units,output,'release',target=target.name)
                except RuntimeError as exc:
                    message = str(exc)
                    assert 'exactly' in message and 'FixedSize' in mismatch.read_text()
                    assert not (output/'build-result.json').exists()
                    report['differentCapacity'].append({'callerCapacity':capacity,'parameterCapacity':8,
                        'nativeSizeOf':9,'compatible':'rejected by FPC fixed VAR type check',
                        'nativeBinSha256':built['sha256'],'diagnostic':message})
                else: raise AssertionError('Mismatched fixed string buffer accepted without validation')
        report['status'] = 'passed'
    except Exception as exc:
        report['status'] = 'failed'
        report['error'] = str(exc)
        raise
    finally:
        name = 'fixed-string-oracle.json' if native_only else 'fixed-string-tests.json'
        (ROOT/'reports'/name).write_text(json.dumps(report,indent=2)+'\n')


if __name__ == '__main__': main()
