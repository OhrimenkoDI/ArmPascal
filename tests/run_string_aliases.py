"""Named zero-terminated strings, alias chains and typed VAR across units."""
import json
import compare_targets as native
from run_record_strings import native_values
from arm_emulator import execute_target
from emulator_version import engine_info
from compat.targets import TARGETS
from compat.frontend import CompatibilityError
import apc

ROOT = native.ROOT
WORK = ROOT/'build/string-alias-tests'
MARKER = 0x600D0025
EXPECTED = [9,13,9,9,3,65,0,90,9,1,81,0,81,0,77,1,8,49,68,0,4,1,301,300]


def main():
    source = ROOT/'tests/fixtures/StringAliasProbe.mpas'
    units = [ROOT/'tests/fixtures/uStringAliases.mpas']
    report = {'status':'running', 'hardwareTested':False, 'emulator':engine_info(),
              'inputs':{p.name:native.sizes.sha(p) for p in [source,*units]}, 'targets':{},
              'scope':'Direct named strings and aliases; typed var parameters; aliases imported across units'}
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
            for profile in ['debug','release']:
                result_out = WORK/target.name/profile
                result = apc.build(source, units, result_out, profile, target=target.name)
                actual, stats = execute_target(result_out, source.stem, len(EXPECTED), MARKER, target)
                assert actual == values, (target.name, profile, actual, values)
                row['profiles'][profile] = {'values':actual, 'binSha256':result['sha256'],
                    'flashBytes':result['flashBytes'], 'staticRamBytes':result['staticRamBytes'],
                    'execution':stats}
            print(target.name, len(values), 'named string native matches per profile', flush=True)
        bad = WORK/'invalid/StringAliasProbe.mpas'
        bad.parent.mkdir(parents=True,exist_ok=True)
        bad.write_bytes(b'program StringAliasProbe; uses uStringAliases; var s:TText8; begin s:=s+s; end.\r\n')
        try: apc.build(bad, units, result_out, 'release', target=target.name)
        except CompatibilityError as exc:
            assert exc.code == 'MP016' and not (result_out/'build-result.json').exists()
            report['invalidatedSuccessMarker'] = str(exc)
        else: raise AssertionError('Unsupported named-string operation accepted')
        report['status'] = 'passed'
    except Exception as exc:
        report['status'] = 'failed'
        report['error'] = str(exc)
        raise
    finally:
        (ROOT/'reports/string-alias-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__ == '__main__': main()
