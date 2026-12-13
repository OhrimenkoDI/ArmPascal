"""Opt-in mparm public interface on a frozen manifest. Inspect only, never run firmware."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT),str(ROOT/'tests')]
import test_external_contracts as sample
from build_servo_f401_usb import SERVO, LIBRARIES, USB_UNITS, verify_snapshot
from check_f401_external_uses import NAMES, LIB
from check_public_extra_servo import EXPECTED
from compat.project import read_project
from compat.public_contracts import audit
from test_mparm_external_contract import digest, read

WORK = ROOT/'build/cc-1431/servo'


def check():
    if not __debug__:
        raise RuntimeError('Assertions required')
    snapshot = verify_snapshot(SERVO)
    project = SERVO/'ServoEEPROM.mppar'
    manifest = read_project(project)
    assert digest(project)=='ab19f045b00472e38ecef7cc808e9f8eb4e71615659b2ba14fa5887043735ff3'
    assert all((SERVO/path).resolve().is_relative_to(ROOT) for path in [*manifest['files'], *manifest['paths']])
    units = [SERVO/'uMCUConfig.mpas',*(ROOT/'libraries/usb'/(name+'.mpas') for name in USB_UNITS)]
    provider = units.pop()
    args = (project,provider.name,provider,NAMES)
    before = audit(*args,units=units)
    flags = ['--fpc-settings','--exclude-unit',provider.name,'--emcl-unit',LIB+'='+str(provider),
             *('--unit='+str(p) for p in units),*('--library='+s for s in LIBRARIES),
             '--fix','servo-flash-addresses']
    legacy = ['--','-MSF','-N',str(project),LIB,*manifest['files']]
    rejected = WORK/'all'
    error = sample.build(['mparm','--output',str(rejected),'--all-public',*flags,*legacy],1)
    assert 'MPARM005' in error and 'missing in replacement (4 of 10' in error,error
    assert not (rejected/'build-result.json').exists()
    selected = ['--public-routine='+name for name in NAMES]
    images = []
    for profile in ('debug','release'):
        cmd = ['mparm','--profile',profile,*flags,*selected,'--public-sha256',before['contractSha256'],*legacy]
        for repeat in (False,True):
            out = WORK/(profile+('-replay' if repeat else ''))
            if repeat:
                cmd = ['mparm',*driver['driverArguments'],'--',*driver['legacyArguments']]
            assert 'MPARM005:' in sample.build([cmd[0],'--output',str(out),*cmd[1:]],0)
            data = read(out)
            driver = data['mparmInvocation']
            checked = data['publicContract']
            assert data['target']=='STM32F401CC' and data['profile']==profile
            assert data['sha256']==EXPECTED[profile]==digest(out/'ServoEEPROM.bin')
            assert checked['contractSha256']==before['contractSha256']
            assert len(checked['omittedRoutines'])==4 and len(checked['excludedExternal'])==8
            proof = checked['linked']
            assert set(proof['callPaths'])==set(NAMES)
            assert len(proof['callPaths']['SendBufUSBOTGCDC']) >= 3
            assert proof['elfSha256']==digest(out/'ServoEEPROM.elf')
            assert proof['argumentsSha256']==driver['argumentsSha256']
            external = audit(*args,units=units,expected=before['contractSha256'],result=out/'build-result.json')
            assert external['linked'].pop('markerSha256')==digest(out/'build-result.json')
            assert json.loads(json.dumps(external))==checked
            if repeat:
                assert prior==driver['argumentsSha256']
            prior = driver['argumentsSha256']
            images.append(dict(profile=profile,replay=repeat,linked=proof,flash=data['flashBytes'],ram=data['staticRamBytes']))
            print(profile,repeat,len(proof['callPaths']),data['sha256'])
    assert verify_snapshot(SERVO)==snapshot
    (WORK/'verified.json').write_bytes((json.dumps(images,indent=2)+'\n').encode())


if __name__ == '__main__':
    check()
