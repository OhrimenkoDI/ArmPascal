"""Unchanged ServoEEPROM PWM logic with explicit Timer/Flash test models."""
import json
import shutil
import compare_targets as native
from run_record_strings import native_values
from arm_emulator import execute_target
from emulator_version import engine_info
from compat.targets import TARGETS
import apc

ROOT=native.ROOT
WORK=ROOT/'build/pwm-module-tests'
MARKER=0x600D0044
def packed(pulse):return 0x56530000|pulse
CASES=[('empty boot',[99,1850,1850,1,1,1,packed(1850),packed(1850),0]),
       ('boot after F',[99,1150,1150,1,1,1,packed(1150),packed(1150),0]),
       ('boot after B',[99,1850,1850,1,1,1,packed(1850),packed(1850),0]),
       ('boot after other value',[99,1850,1850,1,1,1,packed(1850),packed(1850),0]),
       ('bad signature',[99,1850,1850,1,1,1,packed(1850),packed(1850),0]),
       ('read failure',[99,1850,1850,1,1,1,packed(1850),packed(1850),0]),
       ('valid boot write failure',[99,1150,1150,1,1,1,packed(1850),packed(1150),0]),
       ('empty boot write failure',[99,1850,1850,1,1,1,0,packed(1850),0]),
       ('set1500',[1,1500,1500,1,1,1,packed(1500),packed(1500),0]),
       ('off',[1,0,65535,1,2,2,packed(0),packed(0),0]),
       ('set1700 write failure',[0,1700,1700,2,3,3,packed(0),packed(1700),0]),
       ('off write failure',[0,0,65535,2,4,4,packed(0),packed(0),0])]


def main():
    source=ROOT/'tests/fixtures/PWMModuleProbe.mpas'
    snapshot=ROOT/'legacy-snapshots/autonomy-20261206/ServoEEPROM/uPWM.mpas'
    assert native.sizes.sha(snapshot)=='7f9b75398661c1d28f21ea9d75b394a6a18cbe239ae9c1ee6d6387ba763031e2'
    copied=WORK/'inputs/uPWM.mpas';copied.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(snapshot,copied)
    units=[copied,ROOT/'tests/fixtures/pwm-model/uFlash.mpas',ROOT/'tests/fixtures/pwm-model/uTim3DMA401.mpas']
    expected=[v for name,values in CASES for v in values]
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'inputSha256':{p.name:native.sizes.sha(p) for p in [source,*units]},
            'scope':'Complete unchanged uPWM logic with explicit Timer/Flash test doubles. No hardware pulse timing, DMA, erase/program, endurance or power-loss validation.',
            'observationNames':['status','currentPulse','timerChannel1','timerModeCalls','timerCalls','writeAttempts','storedBytes','lastAttemptBytes','timerModelFailures'],
            'cases':dict(CASES),'targets':{},
            'behavior':'PWMSet applies before attempting FlashWrite; current/timer value changes even when storage returns false. Compatibility preserved, not silently fixed.'}
    try:
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target)
            out,built=native.build_native(compiler,target,source,units)
            values=native_values(out,built,target,compiler,source.stem,len(expected),MARKER)
            assert values==expected,(target.name,[(i,v,e) for i,(v,e) in enumerate(zip(values,expected)) if v!=e])
            row={'nativeValues':values,'nativeInputs':built['inputHashes'],'nativeBinSha256':built['sha256'],
                 'nativeFlashBytes':built['flashBinBytes'],'nativeStaticRamBytes':built['staticRamBytes'],'profiles':{}}
            report['targets'][target.name]=row
            for profile in ['debug','release']:
                out=WORK/target.name/profile
                built=apc.build(source,units,out,profile,target=target.name)
                actual,stats=execute_target(out,source.stem,len(expected),MARKER,target)
                assert actual==values,(target.name,profile,[(i,v,e) for i,(v,e) in enumerate(zip(actual,values)) if v!=e])
                row['profiles'][profile]={'values':actual,'binSha256':built['sha256'],'flashBytes':built['flashBytes'],
                                         'staticRamBytes':built['staticRamBytes'],'execution':stats}
            print(target.name,'12 PWM scenarios / 108 native observations passed per profile',flush=True)
        assert native.sizes.sha(copied)==native.sizes.sha(snapshot)
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/pwm-module-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
