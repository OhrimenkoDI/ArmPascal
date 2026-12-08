"""Run four bounded Ethernet address copies against mPARM listing instructions."""
import itertools
import json
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import apc
from compat.corpus import verify_snapshot
from compat.fixes import prepare_fixed_sources
from compat.frontend import CompatibilityError, tokenize
from compat.rtl import sha
import run_goz_window_ether_addresses as probe
from run_dma_config import write


ROOT=apc.ROOT
WORK=ROOT/'build/legacy-ether-address-copies'
SOURCES=ROOT/'legacy-snapshots/autonomy-20261206'
LISTINGS=ROOT/'legacy-snapshots/listings-20261207'
PROJECTS={'Aero15t':'Aero15t','GOZ-Shuttle':'G3D','GOZ-G2T':'G2T','GOZ-Window':'GOZWindow'}
FIX='ether-address-copies'


def normalized(source):
    return [token.text.lower() for token in tokenize(source,'probe') if token.kind not in ('space','comment')]


def isolate(path, fix=FIX):
    original=path.read_bytes().decode('cp1251')
    (prepared,), remaining, applied=prepare_fixed_sources([path],[original],[fix])
    assert not remaining and applied[0]['sha256']==sha(path)
    assert list(map(len,original.splitlines(keepends=True)))==list(map(len,prepared.splitlines(keepends=True)))
    start, stop=(prepared.index('Procedure '+name) for name in ('GetMAC','Swap_Word'))
    routines=prepared[start:stop]
    headers=[line for line in routines.splitlines() if line.startswith('Procedure ')]
    assert len(headers)==len(probe.ROUTINES) and 'asm' not in routines.lower()
    return headers,routines


def listing_code(path):
    listing=path.read_text(encoding='cp1251')
    code=bytearray(0x200)
    entries,raw_routines={},{}
    for idx,(name,widths) in enumerate(probe.ROUTINES.items(),1):
        block,=re.findall(rf'^Drv_Ethernet_{name}:\n(.*?)^; end of Drv_Ethernet_{name}$',
                          listing,re.M|re.S|re.I)
        rows=re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)\s+([A-Za-z]+)',block,re.M)
        assert [row[2].upper() for row in rows] == ['LDR','STR']+(['LDRH','STRH'] if len(widths)==2 else [])+['BX']
        offset=idx*0x20
        entries[name]=probe.TARGET.flash_base+offset
        address=int(rows[0][0],16)
        parts=[]
        for reference, opcode, _ in rows:
            assert int(reference,16)==address
            digits=bytes.fromhex(opcode)
            assert len(digits) in (2,4)
            parts.append(b''.join(digits[i:i+2][::-1] for i in range(0,len(digits),2)))
            address+=len(digits)
        raw=b''.join(parts)
        code[offset:offset+len(raw)]=raw
        raw_routines[name]=raw.hex()
    return probe.machine(bytes(code)),entries,raw_routines


def project_attempt(project):
    bindings=json.loads((ROOT/'reports/include-dependencies.json').read_bytes())['bindings']
    key=project.parent.name+'/'+project.name
    includes=[ROOT/name for name in bindings.get(key,[])]
    directories=[project.parent,*includes]
    if project.parent.name=='GOZ-G2T':
        directories.append(SOURCES/'GOZ-Shuttle')
    for folder in directories:
        verify_snapshot(folder)
    digest=sha(project)
    try:
        built=apc.build(project,[],WORK/'projects'/project.parent.name,'release',include_dirs=includes,fixes=[FIX])
    except CompatibilityError as error:
        assert 'Nested/assembler routine body' not in str(error) or 'Drv_Ethernet.mpas' not in str(error),error
        status,message='stopped',str(error).replace(str(project.parent),'$SNAPSHOT')
    else:
        status,message=built['status'],None
    assert sha(project)==digest
    for folder in directories:
        verify_snapshot(folder)
    return {'projectSha256':digest,'status':status,'diagnostic':message,'snapshotsVerified':True}


def main():
    report={'status':'passed','hardwareTested':False,'fix':FIX,'projects':{},'profiles':[]}
    original_sources={}
    references={}
    for project,basename in PROJECTS.items():
        path=SOURCES/project/'Ethernet/Drv_Ethernet.mpas'
        verify_snapshot(path.parents[1])
        original_sources[project]=isolate(path)
        listing=LISTINGS/project/(basename+'.lst')
        machine,entries,opcodes=listing_code(listing)
        references[project]=machine,entries
        report['projects'][project]={'sourceSha256':sha(path),'listingSha256':sha(listing),'opcodes':opcodes}
    headers,routines=original_sources['GOZ-Window']
    assert all(normalized(source)==normalized(routines) for _,source in original_sources.values())
    assert isolate(SOURCES/'GOZ-Window/Ethernet/Drv_Ethernet.mpas','goz-window-ether-addresses')==(headers,routines)
    unit=write(WORK/'inputs/Drv_Ethernet.mpas','''unit Drv_Ethernet;
type TMAC_Addr = array[0..5] of Byte;
     TIP_Addr = array[0..3] of Byte;
'''+ '\n'.join(headers)+'\nimplementation\n'+routines+'end.\n')
    source=probe.probe_source(WORK/'inputs')

    for profile in ('debug','release'):
        current,symbols,details=probe.compile_probe(source,unit,WORK/profile,profile)
        comparisons=0
        for name,widths in probe.ROUTINES.items():
            entry,=(address for label,address in symbols.items() if label.startswith(f'DRV_ETHERNET_$$_{name.upper()}$'))
            for start,end in itertools.product(range(12),repeat=2):
                want=probe.oracle(widths,start,end)
                actual=probe.invoke(current,entry,name,start,end)
                assert actual==want,(profile,name,start,end,actual,want)
                for project,(machine,entries) in references.items():
                    previous=probe.invoke(machine,entries[name],name,start,end)
                    assert actual==previous,(project,profile,name,start,end,actual,previous)
                    comparisons+=1
        report['profiles'].append(dict(details,comparisons=comparisons))
        print(profile,comparisons,'byte-accurate comparisons',flush=True)

    for project,basename in PROJECTS.items():
        if project=='GOZ-Window':
            continue
        attempt=project_attempt(SOURCES/project/(basename+'.mppar'))
        report['projects'][project]['projectAttempt']=attempt
        print(project,attempt['diagnostic'] or attempt['status'],flush=True)
    (ROOT/'reports/legacy-ether-address-copies.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
