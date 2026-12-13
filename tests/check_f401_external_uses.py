"""Verify whole-unit replacement on an immutable ServoEEPROM snapshot. Never run these images."""
from pathlib import Path
import json
import os
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests')]
import test_external_contracts as sample
from build_servo_f401_usb import SERVO, LIBRARIES, USB_UNITS, verify_snapshot
from compat.public_contracts import audit
from compat.project import read_project, build_inputs
from test_mparm_external_contract import digest, read

WORK = ROOT/'build/cc-1411/servo'
LIB = '__Lib_USB_32F4xx.emcl'
NAMES = ['USBOTGCDCInit','USBOTGCDCProcess','USBOTGCDCAvailable','USBOTGCDCReadByte',
         'USBOTGCDCConfigured','SendBufUSBOTGCDC']


def check():
    if not __debug__:
        raise RuntimeError('Assertions required')
    verify_snapshot(SERVO)
    project = SERVO/'ServoEEPROM.mppar'
    manifest = read_project(project)
    assert manifest['target'] == 'STM32F401CC' and manifest['clockHz'] == 84000000
    assert all((SERVO/path).resolve().is_relative_to(ROOT) for path in manifest['paths'])
    old = SERVO/'uUSBOTGCDC401.mpas'
    assert digest(old) == '40da70676bf0ac983edef12cb17dbd05982a81a6f45e3c401159d6fdcc9f32c5'
    units = [ROOT/'libraries/usb'/f'{name}.mpas' for name in USB_UNITS]
    own = units[-1]
    source_hashes = {p:digest(p) for p in units}
    names = [*manifest['files'], 'uMCUConfig.mpas', *(p.name for p in units[:-1])]
    # Independent build description only. Keep the snapshot and every Pascal file untouched.
    probe = sample.write(WORK/'ServoEEPROM.mppar',
                         '[DEVICE]\nName=STM32F401CC\nClock=84000000\n[FILES]\n'+
                         ''.join(f'File{i}={name}\n' for i,name in enumerate(names))+
                         '[SEARCH_PATH]\nPath0='+os.path.relpath(SERVO,WORK)+'\nPath1='+
                         os.path.relpath(own.parent,WORK)+'\n')
    selected, flags, _, _ = build_inputs(probe, [old.name])
    assert not flags and selected == [*(SERVO/name for name in manifest['files'] if name != old.name),
                                      SERVO/'uMCUConfig.mpas', *units[:-1]]

    api = audit(probe,old.name,own,NAMES)
    assert len(api['matchedRoutines'])==6 and len(api['excludedExternal'])==8
    assert api['omittedRoutines']==['CDCClassInit','CDCClassDeInit','CDCClassSetup','CDCEP0RxReady']
    try:
        audit(probe,old.name,own)
    except ValueError as exc:
        assert 'missing in replacement (4 of 10' in str(exc), exc
    else:
        raise AssertionError('The provider does not implement all ten ordinary routines')
    report = dict(checkedBinaryABI=False, checkedImplementation=False, publicAudit=api,
                  inputs={p.relative_to(ROOT).as_posix():digest(p) for p in [project,old,probe,*selected,own]},
                  images={})

    def options(path, out, profile, strict):
        contract = ['--external-contract',LIB+'='+old.name] if strict else []
        return ['mparm','--fpc-settings','--exclude-unit',old.name,'--emcl-unit',LIB+'='+str(own),
                *contract,'--profile',profile,'--output',str(out),'--fix','servo-flash-addresses',
                *('--library='+s for s in LIBRARIES),'--','-MSF','-N',str(path),LIB,*read_project(path)['files']]

    for path, label, expected in ((project,'snapshot','needs active source for USES unit armusbep0'),
                                  (probe,'expanded','missing in replacement (8 of 8 required names absent)')):
        out = WORK/label
        err = sample.build(options(path,out,'release',True),1)
        assert 'MPARM005' in err and 'MP028' in err and expected in err,err
        assert not (out/'build-result.json').exists()
        report[label] = err.replace(str(ROOT),'<root>')

    for profile in ('debug','release'):
        out = WORK/'whole-unit'/profile
        assert 'MPARM005' in sample.build(options(probe,out,profile,False),0)
        data = read(out)
        assert data['target']==manifest['target'] and data['profile']==profile
        assert data['sha256']==digest(out/'ServoEEPROM.bin')
        rule, = data['mparmInvocation']['vendorUnits']
        assert 'externalContract' not in rule and rule['sha256']==source_hashes[own]
        code = (out/'ServoEEPROM.disasm.txt').read_text('ascii')
        for name in NAMES:
            assert re.search(r'\bbl\s+\w+ <UUSBOTGCDC401_\$\$_'+name.upper()+r'(?:\$[^>]*)?>',code),name
        linked = audit(probe,old.name,own,NAMES,expected=api['contractSha256'],result=out/'build-result.json')['linked']
        assert set(linked['callPaths'])==set(NAMES)
        assert len(linked['callPaths']['SendBufUSBOTGCDC']) >= 3
        report['images'][profile] = dict(linked=linked,sha256=data['sha256'],flash=data['flashBytes'],ram=data['staticRamBytes'],
                                         disassembly=digest(out/'ServoEEPROM.disasm.txt'))
    verify_snapshot(SERVO)
    assert all(digest(path)==value for path,value in source_hashes.items())
    (WORK/'verified.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
    print('Verified strict rejection and two whole-unit builds, no execution',report['images'])


if __name__ == '__main__':
    check()
