"""Unchanged ServoEEPROM uCLI6 with explicit in-memory USB/PWM test doubles."""
import json
import shutil
import compare_targets as native
from run_record_strings import native_values
from arm_emulator import execute_target
from emulator_version import engine_info
from compat.targets import TARGETS
import apc

ROOT=native.ROOT
WORK=ROOT/'build/cli-module-tests'
MARKER=0x600D0042
HELP='servo 1000..2000 | servo get | servo off\r\n'
RANGE='ERR: RANGE 1000..2000 us\r\n'
UNKNOWN='ERR: UNKNOWN; TYPE help\r\n'
ERROR='ERR: FLASH WRITE\r\n'
CASES=[('help',HELP,1500,0),('get','SERVO CH1=1500 us\r\n',1500,0),
       ('1000 CRLF','SERVO CH1=1000 us\r\n',1000,1),('2000','SERVO CH1=2000 us\r\n',2000,2),
       ('999',RANGE,2000,2),('2001',RANGE,2000,2),('65536',RANGE,2000,2),
       ('off','SERVO CH1=OFF\r\n',0,3),('get zero','SERVO CH1=0 us\r\n',0,3),
       ('uppercase',UNKNOWN,0,3),('invalid digit',RANGE,0,3),('empty CRLF','',0,3),
       ('unknown',UNKNOWN,0,3),('partial prefix','',0,3),
       ('partial completion','SERVO CH1=1500 us\r\n',1500,4),
       ('two commands',HELP+'SERVO CH1=1500 us\r\n',1500,4),
       ('write failure',ERROR,1500,5),('off failure',ERROR,1500,6),
       ('oversized line',UNKNOWN,1500,6),('recovery','SERVO CH1=1500 us\r\n',1500,7)]


def digest(text):
    value=0x811C9DC5
    for b in text.encode('ascii'):value=((value^b)*16777619)&0xffffffff
    return value


def main():
    source=ROOT/'tests/fixtures/CliModuleProbe.mpas'
    snapshot=ROOT/'legacy-snapshots/autonomy-20261206/ServoEEPROM/uCLI6.mpas'
    assert native.sizes.sha(snapshot)=='4e3dddfa25e3c5cfd2fecf5aeaeeb3866656768f2bc368433b2f60401428e337'
    copied=WORK/'inputs/uCLI6.mpas';copied.parent.mkdir(parents=True,exist_ok=True)
    shutil.copy2(snapshot,copied)
    units=[copied,ROOT/'tests/fixtures/uUSBOTGCDC401.mpas',ROOT/'tests/fixtures/uPWM.mpas']
    expected=[v for label,response,pulse,calls in CASES for v in [digest(response),len(response),pulse,calls]]
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'inputSha256':{p.name:native.sizes.sha(p) for p in [source,*units]},
            'scope':'Complete unchanged uCLI6 only, linked with explicit USB/PWM test doubles. Not a complete ServoEEPROM build or peripheral validation.',
            'cases':[{'name':name,'response':response,'savedPulse':pulse,'writeAttempts':calls} for name,response,pulse,calls in CASES],
            'targets':{}}
    try:
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target)
            out,built=native.build_native(compiler,target,source,units,libraries=['__Lib_String.emcl'])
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
            print(target.name,'20 CLI scenarios / 80 native observations passed per profile',flush=True)
        assert native.sizes.sha(copied)==native.sizes.sha(snapshot)
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/cli-module-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
