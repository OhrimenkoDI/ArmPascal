"""Typed ASCII and exact copied CLI6ReadWord from ServoEEPROM; no USB/PWM mocks."""
import hashlib
import json
import compare_targets as native
from run_record_strings import native_values
from arm_emulator import execute_target
from emulator_version import engine_info
from compat.targets import TARGETS
import apc

ROOT=native.ROOT
WORK=ROOT/'build/ascii-tests'
EXPECTED=[48,65,0,127,128,255,1,65,1,1,1,1,0,3,13,10,
          0,0,1,0,1,65535,0,0,0,0,0,0,0,0,0,0,1,42,1,1500,0,0,0,0]
MARKER=0x600D0040


def main():
    source=ROOT/'tests/fixtures/AsciiIndexProbe.mpas'
    snapshot=ROOT/'legacy-snapshots/autonomy-20261206/ServoEEPROM/uCLI6.mpas'
    data=snapshot.read_bytes()
    assert hashlib.sha256(data).hexdigest()=='4e3dddfa25e3c5cfd2fecf5aeaeeb3866656768f2bc368433b2f60401428e337','Snapshot changed'
    start=data.index(b'function CLI6ReadWord(')
    end=data.index(b'procedure CLI6SendPulse;',start)
    routine=data[start:end]
    # Keep the actual routine bytes unchanged, including its original newlines.
    assert b'function ' not in routine[len(b'function '):]
    unit=WORK/'inputs/uReadWord.mpas';unit.parent.mkdir(parents=True,exist_ok=True)
    declaration=routine.splitlines()[0]
    unit.write_bytes(b'unit uReadWord;\r\n'+declaration+b'\r\nimplementation\r\n'+routine+b'end.\r\n')
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'probeSha256':native.sizes.sha(source),'snapshotSha256':native.sizes.sha(snapshot),
            'copiedRoutineSha256':hashlib.sha256(routine).hexdigest(),'unitSha256':native.sizes.sha(unit),
            'scope':'40 observations including 12 parser cases. Unchanged CLI6ReadWord only; not the complete uCLI6 or ServoEEPROM project.',
            'targets':{}}
    try:
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target)
            out,built=native.build_native(compiler,target,source,[unit],libraries=['__Lib_String.emcl'])
            values=native_values(out,built,target,compiler,source.stem,len(EXPECTED),MARKER)
            assert values==EXPECTED,(target.name,values,EXPECTED)
            row={'nativeValues':values,'nativeInputs':built['inputHashes'],'nativeBinSha256':built['sha256'],
                 'nativeFlashBytes':built['flashBinBytes'],'nativeStaticRamBytes':built['staticRamBytes'],'profiles':{}}
            report['targets'][target.name]=row
            for profile in ['debug','release']:
                out=WORK/target.name/profile
                built=apc.build(source,[unit],out,profile,target=target.name)
                actual,stats=execute_target(out,source.stem,len(EXPECTED),MARKER,target)
                assert actual==values,(target.name,profile,actual,values)
                row['profiles'][profile]={'values':actual,'binSha256':built['sha256'],'flashBytes':built['flashBytes'],
                                         'staticRamBytes':built['staticRamBytes'],'execution':stats}
            print(target.name,len(values),'native ASCII/parser matches per profile',flush=True)
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/ascii-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
