"""Unchanged CRC16 modules from Aero15t and GOZ, with independent bitwise oracle."""
import json
import shutil
import compare_targets as native
from run_record_strings import native_values
from arm_emulator import execute_target
from emulator_version import engine_info
from compat.targets import TARGETS
import apc

ROOT=native.ROOT
WORK=ROOT/'build/crc16-tests'
SIZES=[0,1,2,9,16,31,64,99,100]
MARKER=0x600D0048
SOURCES={'Aero15t':'1a3757677a9c8922f48902a772402be20bb2000e3ecc5d213b5384a6da77c072',
         'GOZ-G2T':'e2e9b9c0ce8f8e298db8adf6c09900fb7c620974434971dd7745301b3865c0a8'}


def crc16(data):
    crc=65535
    for value in data:
        crc^=value
        for _ in range(8):crc=(crc>>1)^ (0xA001 if crc&1 else 0)
    return ((crc>>8)|(crc<<8))&65535


def expected_values():
    result=[]
    for data in [bytes(100),bytes([255])*100,bytes((i*37+11)&255 for i in range(100))]:
        for count in SIZES:result.extend([crc16(data[:count])]*2)
    result.append(crc16(b'123456789'))
    assert result[-1]==0x374B
    return result


def main():
    assert native.sizes.sha(ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Libs/uCRC16.mpas')==SOURCES['GOZ-G2T']
    source=ROOT/'tests/fixtures/Crc16Probe.mpas'
    expected=expected_values()
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'probeSha256':native.sizes.sha(source),'sizes':SIZES,'expected':expected,'projects':{},
            'scope':'Two byte-identical copied CRC16 modules; 55 results per build, including empty input and three patterns. No peripheral models. GOZ-Window source has the same SHA as GOZ-G2T.'}
    try:
        for project,sha in SOURCES.items():
            snapshot=ROOT/'legacy-snapshots/autonomy-20261206'/project/'Libs/uCRC16.mpas'
            assert native.sizes.sha(snapshot)==sha,'Snapshot changed'
            unit=WORK/project/'inputs/uCRC16.mpas';unit.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(snapshot,unit)
            project_row={'unitSha256':sha,'targets':{}};report['projects'][project]=project_row
            native.WORK=WORK/project/'native'
            for target in TARGETS.values():
                compiler=native.prepare_native(target)
                out,built=native.build_native(compiler,target,source,[unit])
                values=native_values(out,built,target,compiler,source.stem,len(expected),MARKER)
                assert values==expected,(project,target.name,values,expected)
                row={'nativeValues':values,'nativeInputs':built['inputHashes'],'nativeBinSha256':built['sha256'],
                     'nativeFlashBytes':built['flashBinBytes'],'nativeStaticRamBytes':built['staticRamBytes'],'profiles':{}}
                project_row['targets'][target.name]=row
                for profile in ['debug','release']:
                    out=WORK/project/target.name/profile
                    built=apc.build(source,[unit],out,profile,target=target.name)
                    actual,stats=execute_target(out,source.stem,len(expected),MARKER,target)
                    assert actual==values,(project,target.name,profile,actual,values)
                    row['profiles'][profile]={'values':actual,'binSha256':built['sha256'],'flashBytes':built['flashBytes'],
                                             'staticRamBytes':built['staticRamBytes'],'execution':stats}
                print(project,target.name,'55 CRC16 native and bitwise oracle matches per profile',flush=True)
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/crc16-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
