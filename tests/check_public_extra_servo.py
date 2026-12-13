"""Audit the unchanged F401CC ServoEEPROM project manifest with explicit --unit inputs.

Only inspect the two linked firmware images. Never execute them on hardware or in a model.
"""
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT),str(ROOT/'tests')]
import test_external_contracts as sample
from build_servo_f401_usb import SERVO, LIBRARIES, USB_UNITS, verify_snapshot
from check_f401_external_uses import NAMES
from compat.project import read_project
from test_mparm_external_contract import digest, read

WORK = ROOT/'build/cc-1421/servo'
EXPECTED = {
    'debug':'cc85437953f455fde437b0ca98fc8bf4aa528ca53b3d8713a99ba299bb23d0b6',
    'release':'db06ff3d8c1879cba8c765a63f2c0319b0d17e59a3034447e14103626c39732e',
}


def contract(options, error=None):
    cmd = [sys.executable,'-B','-m','compat.public_contracts',*options]
    proc = subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True,timeout=60)
    if error is not None:
        assert proc.returncode==1 and error in proc.stderr and not proc.stdout,proc.stderr
        return proc.stderr
    assert proc.returncode==0,proc.stderr
    return json.loads(proc.stdout)


def check():
    if not __debug__:
        raise RuntimeError('Assertions required')
    snapshot = verify_snapshot(SERVO)
    project = SERVO/'ServoEEPROM.mppar'
    project_hash = digest(project)
    assert project_hash=='ab19f045b00472e38ecef7cc808e9f8eb4e71615659b2ba14fa5887043735ff3'
    manifest = read_project(project)
    assert manifest['target']=='STM32F401CC'
    assert all((SERVO/path).resolve().is_relative_to(ROOT) for path in [*manifest['files'], *manifest['paths']])
    search = [WORK/'Defs',WORK/'Uses/ST M4',SERVO,WORK/'Timer']
    for path in search:
        if path != SERVO:
            path.mkdir(parents=True,exist_ok=True)
            assert not any(path.iterdir())
    flags = '-MSF -DBG -pSTM32F401CC -UICD -LHF -BIN -Y -DL -SSA -RA -O11111114 -fo84'.split()
    libraries = ['__Lib_'+s+'.emcl' for s in (
        'Math MathDouble Delays System_4XX GPIO_32F401x_Defs GPIO_32F4x1 String Conversions '
        'Trigon Button I2C_32F4x1_123 UART_126 USB_32F4xx').split()]
    legacy = [*flags,'-N'+str(project),*('-SP'+str(p)+'\\' for p in search),*libraries,*manifest['files']]
    units = [SERVO/'uMCUConfig.mpas',*(ROOT/'libraries/usb'/(name+'.mpas') for name in USB_UNITS)]
    provider = units.pop()
    provider_hash = digest(provider)
    extra = [dict(source=str(p),unit=p.stem,sha256=digest(p)) for p in units]
    unit_options = ['--unit='+str(p) for p in units]
    preflight = [str(project),'--exclude-unit',provider.name,'--replacement',str(provider),
                 *('--include-dir='+str(p) for p in search)]
    selected = ['--routine='+name for name in NAMES]
    arguments = [*preflight,*unit_options,*selected]
    options = ['--fpc-settings','--exclude-unit',provider.name,'--emcl-unit',libraries[-1]+'='+str(provider),
               *unit_options,*('--library='+s for s in LIBRARIES),'--fix','servo-flash-addresses']
    missing = contract([*preflight,*selected],'needs active source for USES unit armusbep0')
    all_public = contract([*preflight,*unit_options,'--all-public'],'missing in replacement (4 of 10')
    checked = contract(arguments)
    assert checked['extraUnits']==extra and len(extra)==11
    assert checked['project']==str(project) and checked['target']==manifest['target']
    assert [row['name'] for row in checked['matchedRoutines']]==NAMES
    assert checked['omittedRoutines']==['CDCClassInit','CDCClassDeInit','CDCClassSetup','CDCEP0RxReady']
    assert not checked['checkedExternal'] and len(checked['excludedExternal'])==8
    assert not checked['checkedImplementation'] and not checked['checkedBinaryABI']
    prior = ['--expect-sha256',checked['contractSha256']]
    contract([*preflight,*unit_options[::-1],*selected,*prior], 'contract hash mismatch')

    denied = WORK/'external'
    message = sample.build(['mparm','--output',str(denied),*options,'--external-contract',
                            libraries[-1]+'='+provider.name,'--',*legacy],1)
    assert 'MP028:' in message and '8 of 8 required names absent' in message,message
    assert not (denied/'build-result.json').exists()
    report = dict(snapshotProjectSha256=project_hash,preflight=checked,publicArguments=arguments,
                  missingUnits=missing,missingPublic=all_public,strictExternal=message,images={})
    for profile in ('debug','release'):
        out = WORK/profile
        cmd = ['mparm','--output',str(out),'--profile',profile,*options,'--',*legacy]
        diagnostics = sample.build(cmd,0)
        assert 'MPARM005:' in diagnostics and 'MPARM003:' in diagnostics
        data = read(out)
        assert data['legacyProject']['path']==str(project)
        assert data['mparmInvocation']['extraUnits']==extra
        assert data['mparmInvocation']['positionalSources']==manifest['files']
        assert data['sha256']==digest(out/'ServoEEPROM.bin')==EXPECTED[profile]
        marker = out/'build-result.json'
        stamp = digest(marker)
        after = contract([*arguments,*prior,'--build-result',str(marker)])
        linked = after.pop('linked')
        assert after==checked and stamp==digest(marker)==linked['markerSha256']
        assert linked['profile']==profile and linked['imageSha256']==data['sha256']
        assert linked['argumentsSha256']==data['mparmInvocation']['argumentsSha256']
        assert linked['elfSha256']==digest(out/'ServoEEPROM.elf')
        assert linked['disassemblySha256']==digest(out/'ServoEEPROM.disasm.txt')
        assert set(linked['callPaths'])==set(NAMES)
        for name,chain in linked['callPaths'].items():
            assert chain[0].lower() in ('main','pascalmain')
            assert chain[-1].startswith('UUSBOTGCDC401_$$_'+name.upper())
        assert len(linked['callPaths']['SendBufUSBOTGCDC']) >= 3
        assert digest(project)==project_hash
        report['images'][profile]=dict(linked=linked,flash=data['flashBytes'],ram=data['staticRamBytes'])
        print(profile,data['sha256'],len(linked['callPaths']),'call paths')
    assert digest(provider)==provider_hash and all(digest(Path(e['source']))==e['sha256'] for e in extra)
    assert snapshot==verify_snapshot(SERVO)
    (WORK/'verified.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__ == '__main__':
    check()
