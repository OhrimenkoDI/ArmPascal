"""Bench a complete GOZ-Shuttle or GOZ-G2T Release and restore the live Flash."""

import argparse
from datetime import datetime, timezone
import ipaddress
import json
from pathlib import Path
import struct
import time

from compat.armbuild import validate_image
from compat.corpus import verify_snapshot
from compat.project import build_inputs
from run_goz_f767_flash_bench import (DEFAULT_SERIAL, IPv4Ping, Programmer, ROOT, TARGET,
                                     find_interface, observe_network, path_in_build, powershell_json,
                                     record_report, sha, utc)


PROFILES = {
    'GOZ-Shuttle': ('G3D', 29, {'t2g3d'}, 110512, '892bee46ebefcdc37e0b9039ca17f937f0ee145a0c514b94d808d81535b36afd'),
    'GOZ-G2T': ('G2T', 35, {'g6t','t11'}, 106192, '5d61a34a2e54a3f4a3bf61de1a880bbb2a19f51f90dbd3550caefc15fec629ac'),
}
ARCHIVES = ROOT/'build/f767-legacy-bench-preflight'
ENDPOINT = ipaddress.IPv4Address('192.168.99.20')
HOST = ipaddress.IPv4Address('192.168.99.10')
MAC = 'de-ad-c0-a8-63-14'


def validate_artifact(artifact, project):
    stem,count,flags,reference_bytes,reference_sha=PROFILES[project]
    snapshot=ROOT/'legacy-snapshots/autonomy-20261206'/project
    verify_snapshot(snapshot)
    project_file=snapshot/(stem+'.mppar')
    sources,defines,_,original=build_inputs(project_file)
    reference=(ARCHIVES/project/(stem+'.bin')).read_bytes()
    if len(reference)!=reference_bytes or sha(reference)!=reference_sha:
        raise ValueError('The copied mPARM reference does not match the recorded archive')
    raw=(artifact/'build-result.json').read_bytes()
    build=json.loads(raw)
    if (build['status'],build['profile'],build['target'])!=('passed','release',TARGET.name):
        raise ValueError('Expected a complete STM32F767ZI Release')
    if Path(build['elf']).stem.casefold()!=stem.casefold():
        raise ValueError('The Release ELF does not belong to the requested project')
    legacy=build['legacyProject']
    if (legacy['excludedUnits'] or legacy.get('additionalSources') or len(sources)!=count
            or Path(legacy['path']).resolve()!=project_file or legacy['sha256']!=original['sha256']
            or list(map(Path,legacy['sources']))!=sources):
        raise ValueError('Expected the complete archived .mppar and exact source order')
    preprocessing=build['preprocessing']
    if ([Path(row['path']) for row in preprocessing['definesFiles']]!=defines
            or set(preprocessing['flags']).intersection({'g6t','t11','t2g3d'})!=flags
            or any(sha(Path(row['path']).read_bytes())!=row['sha256'] for row in preprocessing['definesFiles'])):
        raise ValueError('The preprocessing selectors or directive files differ from the archive')
    image=(artifact/(stem+'.bin')).read_bytes()
    if (len(image),sha(image))!=(build['flashBytes'],build['sha256']):
        raise ValueError('Release metadata does not match its BIN')
    symbol_bytes=(artifact/(stem+'.symbols.txt')).read_bytes()
    symbols={parts[2]:int(parts[0],16) for line in symbol_bytes.decode('ascii').splitlines()
             if len(parts:=line.split())==3}
    validate_image(TARGET,image,symbols)
    vectors=struct.unpack_from(f'<{TARGET.vector_bytes//4}I',image)
    for binding in build['interruptBindings']:
        slot=binding['vectorIndex']
        if not 1<=slot<len(vectors) or vectors[slot]!=(symbols[f'APC_ENTRY_{slot}']|1):
            raise ValueError(f'IRQ {slot} does not match the build metadata')
    return image, {'project':project,'sourceCount':count,'flags':sorted(flags),
                   'referenceBytes':reference_bytes,'referenceSha256':reference_sha,
                   'flashBytes':len(image),'sha256':sha(image),'byteChange':len(image)-reference_bytes,
                   'buildMetadataSha256':sha(raw),'symbolsSha256':sha(symbol_bytes),
                   'initialSp':vectors[0],'reset':vectors[1],'interruptCount':len(build['interruptBindings'])}


def host_settings(folder,label):
    return powershell_json(folder,label,
        "ConvertTo-Json -InputObject @(Get-NetIPAddress -AddressFamily IPv4 | "
        "Select-Object IPAddress,PrefixLength,InterfaceIndex,AddressState) -Compress")


def legacy_interface(folder, baseline):
    index=int(baseline['InterfaceIndex'])
    candidates=[]
    for row in host_settings(folder,'addresses-before'):
        network=ipaddress.IPv4Interface(f"{row['IPAddress']}/{row['PrefixLength']}")
        if ENDPOINT not in network.network:
            continue
        if int(row['InterfaceIndex'])!=index:
            raise RuntimeError(f'Conflicting host connection also covers {ENDPOINT}')
        candidates.append(row)
    if len(candidates)>1:
        raise RuntimeError('Several existing host addresses cover the candidate network')
    if candidates:
        row,=candidates
        if (str(row['AddressState']).casefold() not in ('preferred','4') or int(row['PrefixLength'])!=24
                or row['IPAddress']==str(ENDPOINT)):
            raise RuntimeError('The existing bench address cannot be used')
        return {**baseline,**row},False
    result=powershell_json(folder,'add-legacy-host-ip',
        f"$r=New-NetIPAddress -InterfaceIndex {index} -IPAddress '{HOST}' -PrefixLength 24 -SkipAsSource $true; "
        "ConvertTo-Json -InputObject @($r | Select-Object IPAddress,PrefixLength,InterfaceIndex) -Compress")
    assert len(result)==1 and result[0]['IPAddress']==str(HOST)
    return {**baseline,**result[0]},True


def remove_alias(folder, index):
    powershell_json(folder,'remove-legacy-host-ip',
        f"Remove-NetIPAddress -InterfaceIndex {int(index)} -IPAddress '{HOST}' -Confirm:$false; "
        "ConvertTo-Json -InputObject @() -Compress")
    if any(row['IPAddress']==str(HOST) and int(row['InterfaceIndex'])==index
           for row in host_settings(folder,'addresses-after')):
        raise RuntimeError('The temporary IPv4 address is still present')


def live_backup(folder, probe):
    images=[]
    for index in (1,2):
        path=folder/f'live-before-{index}.bin'
        probe.call(f'live-before-{index}','-u',hex(TARGET.flash_base),TARGET.flash_bytes,path)
        images.append(path)
    data=images[0].read_bytes()
    if len(data)!=TARGET.flash_bytes or images[1].read_bytes()!=data:
        raise RuntimeError('The two fresh full Flash reads failed verification')
    return images[0],data


def network(folder,label,probe,interface,*,candidate=False):
    if candidate:
        return observe_network(folder,label,interface,IPv4Ping(ENDPOINT,b'ARM Pascal F767 bench'.ljust(32,b'!')),
                               3,probe.hardware_mac,endpoint=ENDPOINT,expected_mac=MAC)
    return observe_network(folder,label,interface,IPv4Ping(),3,probe.hardware_mac)


def run(folder, serial, image, report):
    probe=Programmer(folder,serial)
    touched=False
    alias_added=False
    try:
        report['identity']=probe.identify()
        original=find_interface(folder,None)
        report['baselineNetwork']=network(folder,'baseline',probe,original)
        if report['baselineNetwork']['status']!='passed':
            raise RuntimeError('The current GOZ-Window MAC and ICMP baseline were not confirmed')
        backup,backup_data=live_backup(folder,probe)
        report['rollback']={'file':str(backup),'bytes':len(backup_data),'sha256':sha(backup_data)}
        record_report(folder,report)
        test_interface,alias_added=legacy_interface(folder,original)
        report['candidateInterface']=test_interface
        report['temporaryHostAlias']=alias_added
        time.sleep(2)
        if not any(row['IPAddress']==test_interface['IPAddress'] and
                   int(row['InterfaceIndex'])==int(test_interface['InterfaceIndex']) and
                   str(row['AddressState']).casefold() in ('preferred','4')
                   for row in host_settings(folder,'addresses-ready')):
            raise RuntimeError('Candidate interface address did not become ready')
        stage=folder/'candidate.bin'
        stage.write_bytes(image)
        report['writeAttempted']=True
        record_report(folder,report)
        touched=True
        report['candidateReadback']=probe.program('program-candidate',stage,image)
        report['candidateReset']=probe.reset('candidate-reset')
        time.sleep(3)
        report['candidateNetwork']=network(folder,'candidate',probe,test_interface,candidate=True)
        if report['candidateNetwork']['status']!='passed':
            raise RuntimeError('Candidate did not return valid ARP and three ICMP replies')
        report['candidateDiagnostics']=probe.diagnostics(False)
        if report['candidateDiagnostics']['cfsr'] or report['candidateDiagnostics']['hfsr']:
            raise RuntimeError('The candidate produced a core fault')
        report['candidateStatus']='passed'
    except (Exception, KeyboardInterrupt) as exc:
        report['candidateStatus']='failed'
        report['error']=str(exc)
        if touched:
            try:
                report['candidateDiagnostics']=probe.diagnostics(True)
            except Exception as diagnostic:
                report['diagnosticError']=str(diagnostic)
    finally:
        if touched:
            try:
                report['restoreReadback']=probe.program('restore-live',backup,backup_data)
                report['restoreReset']=probe.reset('restore-reset')
                time.sleep(3)
                report['restoredNetwork']=network(folder,'restored',probe,original)
                report['restoreStatus']=report['restoredNetwork']['status']
            except (Exception, KeyboardInterrupt) as exc:
                report['restoreStatus']='failed'
                report['restoreError']=str(exc)
        if alias_added:
            try:
                remove_alias(folder,int(original['InterfaceIndex']))
                report['cleanup']='passed'
            except Exception as exc:
                report['cleanup']='failed'
                report['cleanupError']=str(exc)
        report['finishedUtc']=utc()
        record_report(folder,report)
    return (report.get('candidateStatus')=='passed' and report.get('restoreStatus')=='passed'
            and report.get('cleanup')!='failed')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project',choices=PROFILES)
    parser.add_argument('artifact',type=Path)
    parser.add_argument('--flash',action='store_true')
    args=parser.parse_args()
    image,artifact=validate_artifact(path_in_build(args.artifact),args.project)
    if not args.flash:
        print(json.dumps(artifact,indent=2))
        return
    folder=ARCHIVES/'live'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')/args.project
    folder.mkdir(parents=True,exist_ok=False)
    report={'startedUtc':utc(),'serial':DEFAULT_SERIAL,'artifact':artifact}
    passed=run(folder,DEFAULT_SERIAL,image,report)
    print(folder/'result.json')
    if not passed:
        raise SystemExit(1)


if __name__=='__main__':
    main()
