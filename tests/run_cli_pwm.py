"""Two unchanged production modules together; only hardware edges are models."""
import json
import shutil
import run_cli_module as cli
import compare_targets as native
from run_record_strings import native_values
from arm_emulator import execute_target
from emulator_version import engine_info
from compat.targets import TARGETS
import apc

ROOT=native.ROOT
WORK=ROOT/'build/cli-pwm-tests'


def main():
    original_probe=ROOT/'tests/fixtures/CliModuleProbe.mpas'
    text=original_probe.read_text(encoding='ascii')
    changes={'program CliModuleProbe;':'program CliPWMProbe;',
             'uses uCLI6,uUSBOTGCDC401,uPWM;':'uses uCLI6,uUSBOTGCDC401,uPWM,uFlash,uTim3DMA401;',
             'MockPWMInit();':'MockFlashReset();MockTimerReset();PWMSet(1500);',
             'MockPWMFail(':'MockFlashFail(','MockPWMCalls()':'MockFlashCalls()'}
    for before,after in changes.items():
        assert before in text,before
        text=text.replace(before,after)
    source=WORK/'inputs/CliPWMProbe.mpas';source.parent.mkdir(parents=True,exist_ok=True)
    source.write_bytes(text.replace('\n','\r\n').encode('ascii'))
    units=[]
    for name,digest in [('uCLI6.mpas','4e3dddfa25e3c5cfd2fecf5aeaeeb3866656768f2bc368433b2f60401428e337'),
                        ('uPWM.mpas','7f9b75398661c1d28f21ea9d75b394a6a18cbe239ae9c1ee6d6387ba763031e2')]:
        snapshot=ROOT/'legacy-snapshots/autonomy-20261206/ServoEEPROM'/name
        assert native.sizes.sha(snapshot)==digest
        copied=source.parent/name;shutil.copy2(snapshot,copied);units.append(copied)
    units += [ROOT/'tests/fixtures/uUSBOTGCDC401.mpas',ROOT/'tests/fixtures/pwm-model/uFlash.mpas',
              ROOT/'tests/fixtures/pwm-model/uTim3DMA401.mpas']
    cases=[]
    for i,(name,response,pulse,calls) in enumerate(cli.CASES):
        # Actual PWM changes before a failed FlashWrite; the earlier PWM test
        # double kept the value on failure. Preserve actual production behavior.
        pulse={16:1700,17:0,18:0}.get(i,pulse)
        cases.append((name,response,pulse,calls+1)) # initial PWMSet(1500)
    expected=[v for name,response,pulse,calls in cases for v in [cli.digest(response),len(response),pulse,calls]]
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'originalProbeSha256':native.sizes.sha(original_probe),
            'inputSha256':{p.name:native.sizes.sha(p) for p in [source,*units]},
            'scope':'Two complete unchanged modules uCLI6+uPWM; USB transport, Flash storage and Timer operations are explicit in-memory models. Not a complete project or hardware test.',
            'cases':[{'name':name,'response':response,'currentPulse':pulse,'writeAttempts':calls} for name,response,pulse,calls in cases],
            'targets':{}}
    try:
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target)
            out,built=native.build_native(compiler,target,source,units,libraries=['__Lib_String.emcl'])
            values=native_values(out,built,target,compiler,source.stem,len(expected),cli.MARKER)
            assert values==expected,(target.name,[(i,v,e) for i,(v,e) in enumerate(zip(values,expected)) if v!=e])
            row={'nativeValues':values,'nativeInputs':built['inputHashes'],'nativeBinSha256':built['sha256'],
                 'nativeFlashBytes':built['flashBinBytes'],'nativeStaticRamBytes':built['staticRamBytes'],'profiles':{}}
            report['targets'][target.name]=row
            for profile in ['debug','release']:
                out=WORK/target.name/profile
                built=apc.build(source,units,out,profile,target=target.name)
                actual,stats=execute_target(out,source.stem,len(expected),cli.MARKER,target)
                assert actual==values,(target.name,profile,[(i,v,e) for i,(v,e) in enumerate(zip(actual,values)) if v!=e])
                row['profiles'][profile]={'values':actual,'binSha256':built['sha256'],'flashBytes':built['flashBytes'],
                                         'staticRamBytes':built['staticRamBytes'],'execution':stats}
            print(target.name,'20 scenarios / 80 observations for actual CLI+PWM passed per profile',flush=True)
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/cli-pwm-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
