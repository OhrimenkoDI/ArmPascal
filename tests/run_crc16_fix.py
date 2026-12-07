"""Opt-in Word-length CRC16 repair, including independent and native references."""
import json
from pathlib import Path
import compare_targets as native
from investigate_crc16_bounds import observe,COUNTS
from run_crc16 import expected_values
from arm_emulator import execute_target
from compat.fixes import plan_fixes,CRC16_AERO_SHA256
from compat.targets import TARGETS
from emulator_version import engine_info
import apc

ROOT=native.ROOT
WORK=ROOT/'build/crc16-count-fix'


def main():
    source=ROOT/'tests/fixtures/Crc16BoundaryProbe.mpas'
    unit=ROOT/'tests/fixtures/legacy/uCRC16.mpas';before=unit.read_bytes()
    assert native.sizes.sha(unit)==CRC16_AERO_SHA256
    original=before.decode('cp1251')
    edits,applied=plan_fixes([unit],[original],['crc16-word-count'])
    corrected=original
    for start,end,replacement in sorted(edits[unit],reverse=True):corrected=corrected[:start]+replacement+corrected[end:]
    native_unit=WORK/'native-input/uCRC16.mpas';native_unit.parent.mkdir(parents=True,exist_ok=True)
    native_unit.write_bytes(corrected.encode('cp1251'))
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),'fix':applied[0],
            'probeSha256':native.sizes.sha(source),'nativeCorrectedSourceSha256':native.sizes.sha(native_unit),
            'targets':{},'scope':'Opt-in fix for exact Aero15t source only. 32-bit counter, widened subtraction and explicit zero guard; caller still owns pointer validity and length. Corrected native private copy is compared with bitwise oracle and FPC fix.'}
    try:
        for target in TARGETS.values():
            rows={};report['targets'][target.name]=rows
            native.WORK=WORK/'native';compiler=native.prepare_native(target)
            out,built=native.build_native(compiler,target,source,[native_unit],options=['-O11111115','-SSA'])
            cases=[observe(out,target,n,compiler) for n in COUNTS]
            assert all(c['status'].startswith('skipped:') or c['correct'] for c in cases),cases
            rows['native-corrected-o5-ssa']={'binSha256':built['sha256'],'inputs':built['inputHashes'],'cases':cases,
                'flashBytes':built['flashBinBytes'],'staticRamBytes':built['staticRamBytes']}
            for profile in ['debug','release']:
                out=WORK/target.name/profile
                built=apc.build(source,[unit],out,profile,target=target.name,fixes=['crc16-word-count'])
                assert built['sourceFixes'][0]['id']=='crc16-word-count'
                cases=[observe(out,target,n) for n in COUNTS]
                assert all(c['status'].startswith('skipped:') or c['correct'] for c in cases),cases
                rows[profile]={'binSha256':built['sha256'],'cases':cases,'flashBytes':built['flashBytes'],
                               'staticRamBytes':built['staticRamBytes'],'sourceFixes':built['sourceFixes']}
                normal=ROOT/'tests/fixtures/Crc16Probe.mpas';normal_out=out/'normal'
                normal_build=apc.build(normal,[unit],normal_out,profile,target=target.name,fixes=['crc16-word-count'])
                actual,stats=execute_target(normal_out,normal.stem,55,0x600D0048,target)
                assert actual==expected_values()
                rows[profile]['normalCases']={'count':55,'binSha256':normal_build['sha256'],'values':actual}
            print(target.name,'corrected native and FPC match bitwise CRC; normal 55-case regression passed',flush=True)
        # Prove the observer notices one extra byte, including at the largest
        # input that fits its reserved G030 test area.
        overread=WORK/'overread-input/Crc16BoundaryProbe.mpas';overread.parent.mkdir(exist_ok=True)
        overread.write_bytes(source.read_bytes().replace(b'ProbeCount);',b'ProbeCount+1);'))
        assert overread.read_bytes()!=source.read_bytes()
        overread_out=WORK/'overread';apc.build(overread,[unit],overread_out,'release',fixes=['crc16-word-count'])
        from investigate_crc16_bounds import EXPECTED,DATA
        from run_crc16 import crc16
        EXPECTED[2048]=crc16(DATA[:2048])
        negative=[observe(overread_out,TARGETS['STM32G030F6'],n) for n in [0,1,1024,2048]]
        assert all(c['status']=='input violation' and c['inputBytesRead']==c['count'] for c in negative),negative
        report['observerRejectsOneExtraByte']=negative
        changed=WORK/'changed/uCRC16.mpas';changed.parent.mkdir(exist_ok=True);changed.write_bytes(before+b' ')
        output=WORK/TARGETS['STM32G030F6'].name/'release'
        try:apc.build(source,[changed],output,'release',fixes=['crc16-word-count'])
        except ValueError as exc:
            assert 'FIX001' in str(exc)
            assert not (output/'build-result.json').exists()
            report['changedSourceRejectedAndMarkerInvalidated']=True
        else:raise AssertionError('Changed source unexpectedly accepted')
        assert unit.read_bytes()==before
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/crc16-count-fix-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
