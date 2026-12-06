"""Native directive oracle, per-source flags, PLD import and cross-CPU execution."""
import json
from pathlib import Path
import sys

import compare_sizes as sizes
from arm_emulator import execute_target
from emulator_version import engine_info
import apc
from compat.targets import TARGETS

ROOT=sizes.ROOT
WORK=ROOT/'build/conditional-tests'


def main():
    source=ROOT/'tests/fixtures/ConditionalProbe.mpas'
    unit=ROOT/'tests/fixtures/ConditionalUnit.mpas'
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'probeSha256':sizes.sha(source),'unitSha256':sizes.sha(unit),
            'oracleTarget':'STM32G030F6_Experimental',
            'flagOraclePolicy':'ProjectFlag explicitly defined in both native source copies; PLD parser validated separately',
            'variants':{}}
    try:
        sizes.WORK=WORK/'native';compiler=sizes.prepare_native()
        report['nativeCompilerSha256']=sizes.sha(compiler/'mPARM.exe')
        report['fpcCompilerSha256']=sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')
        for enabled in [False,True]:
            label='project-flag' if enabled else 'default'
            variants=WORK/'variants'/label;variants.mkdir(parents=True,exist_ok=True)
            for path in [source,unit]:
                raw=path.read_bytes()
                if enabled:raw=raw.replace(b';',b';\r\n{$DEFINE ProjectFlag}',1)
                (variants/path.name).write_bytes(raw)
            sizes.WORK=WORK/'native'/label
            native=sizes.build_native(compiler,variants/source.name,[variants/unit.name],9,0x600D0021)
            expected=[1,2,3,4,5,6,17 if enabled else 7,8,9 if enabled else 10]
            assert native['values']==expected,native['values']
            pld=variants/'flags.pld';pld.write_bytes(b'// project flags\r\npRoJeCtFlAg // shared\r\n' if enabled else b'// empty\r\n')
            row={'nativeValues':native['values'],'nativeBinSha256':native['sha256'],'targets':{}}
            report['variants'][label]=row
            for target in TARGETS.values():
                row['targets'][target.name]={}
                for profile in ['debug','release']:
                    out=WORK/label/target.name/profile
                    built=apc.build(source,[unit],out,profile,target=target.name,defines_files=[pld])
                    values,stats=execute_target(out,'ConditionalProbe',9,0x600D0021,target)
                    assert values==expected,(target.name,profile,values)
                    row['targets'][target.name][profile]={'values':values,'flashBytes':built['flashBytes'],
                                                        'ramBytes':built['staticRamBytes'],'sha256':built['sha256']}
            print('CONDITIONALS PASSED',label,flush=True)
        # CLI flags and PLD flags must create the same image, without leaking FPC flags.
        out=WORK/'cli-flags'
        built=apc.build(source,[unit],out,'release',defines=['PROJECTFLAG'])
        assert built['sha256']==report['variants']['project-flag']['targets']['STM32G030F6']['release']['sha256']
        report['cliFlagMatchesPld']=True
        # A failed preprocessing run invalidates the previously successful marker.
        bad=WORK/'Bad.mpas'
        bad.write_bytes(b'program Bad;\r\n{$IFDEF Unclosed}\r\nbegin end.\r\n')
        try:apc.build(bad,[],out,'release')
        except ValueError as exc:assert 'PP001' in str(exc) and '(2,1)' in str(exc),str(exc)
        else:raise AssertionError('Unclosed conditional accepted')
        assert not (out/'build-result.json').exists()
        report['failedPreprocessingInvalidatesMarker']=True
        # Prove error remapping after removed conditional text against the original line.
        bad.write_bytes(b'program Bad;\r\n{$IFDEF Missing}\r\nignored invalid code;\r\n{$ENDIF}\r\nbegin\r\n  MissingName := 1;\r\nend.\r\n')
        try:apc.build(bad,[],WORK/'source-map','release')
        except RuntimeError as exc:assert str(bad)+'(6,' in str(exc),str(exc)
        else:raise AssertionError('MissingName unexpectedly accepted')
        report['originalErrorLinePreserved']=True
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:
        (ROOT/'reports/conditional-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
