"""Native reference for the entire unchanged USBdsc and its RAM pointer tables.

Executes only USB_Init_desc (address assignments) and reads descriptor bytes.
Does not execute USB peripheral code, a legacy application, or physical hardware.
"""
import json
from datetime import datetime,timezone
import compare_targets as native
from compat.targets import TARGETS
from compat.corpus import verify_snapshot
from run_record_constants import prepare as record_spec,LEGACY,LEGACY_SHA
from run_named_byte_constants import prepare as byte_spec
from run_record_strings import native_values
from run_nvic import write,sha
from emulator_version import engine_info
from investigate_const_pointers import PROFILES,archive_inputs

ROOT=native.ROOT;WORK=ROOT/'build/legacy-usb-table-investigation';MARKER=0x600D008D

def prepare():
    verify_snapshot(LEGACY.parent);assert sha(LEGACY)==LEGACY_SHA
    _,_,records,_=record_spec();_,arrays,_=byte_spec()
    spec={'configDescriptor1':arrays['configDescriptor1'],**{n:records[n] for n in ('strd1','strd2','strd3','strd4')}}
    slots=['USB_config_dsc_ptr[0]',*[f'USB_string_dsc_ptr[{i}]' for i in range(4)]]
    expected=[4,16,4];body=['USB_Init_desc;OutputIndex:=3;',
        'Results[0]:=SizeOf(USB_config_dsc_ptr);Results[1]:=SizeOf(USB_string_dsc_ptr);',
        'Results[2]:=dword(@USB_string_dsc_ptr[1])-dword(@USB_string_dsc_ptr[0]);']
    for (name,raw),slot in zip(spec.items(),slots):
        expected += [len(raw),*raw]
        body += [f'Results[OutputIndex]:=SizeOf({name});Inc(OutputIndex);Ptr:={slot};',
            f'for I:=0 to {len(raw)-1} do begin Results[OutputIndex]:=byte(Ptr^);Inc(Ptr);Inc(OutputIndex);end;']
    for slot in slots:body += [f'Results[OutputIndex]:=dword({slot});Inc(OutputIndex);']
    for name in ('USB_config_dsc_ptr','USB_string_dsc_ptr'):body += [f'Results[OutputIndex]:=dword(@{name});Inc(OutputIndex);']
    count=len(expected)+7
    source=write(WORK/'input/LegacyUSBTableProbe.mpas',f'program LegacyUSBTableProbe;uses USBdsc;\nvar Results:array[0..{count}]of dword;Ptr:^const char;I,OutputIndex:word;\nbegin\n'+'\n'.join(body)+f'\nResults[{count}]:=${MARKER:X};while true do;end.')
    return source,spec,expected,count

def main():
    tracked=['tests/investigate_legacy_usb_tables.py','tests/investigate_const_pointers.py','tests/run_record_constants.py','tests/run_named_byte_constants.py','tests/run_record_strings.py','tests/compare_targets.py','tests/compare_sizes.py','tests/run_nvic.py','tests/emulator_version.py','compat/targets.py']
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
        'scope':'Full unchanged ServoEEPROM/USBdsc, native reference only. Execute address assignments and read descriptor bytes. No USB runtime, peripheral, full application or ARM Pascal implementation claim.',
        'legacyUnit':LEGACY.relative_to(ROOT).as_posix(),'legacyUnitSha256':LEGACY_SHA,
        'sourceHashes':{p:sha(ROOT/p) for p in tracked},'emulator':engine_info(),'targets':{}}
    try:
        source,spec,expected,count=prepare();report['wrapperSha256']=sha(source);report['specification']={n:b.hex() for n,b in spec.items()}
        for target in TARGETS.values():
            native.WORK=WORK/'compiler-copies'/target.name;compiler=native.prepare_native(target)
            row={};report['targets'][target.name]=row
            for profile,options in PROFILES.items():
                native.WORK=WORK/'cases'/target.name/profile
                out,built=native.build_native(compiler,target,source,[LEGACY],options=options)
                values=native_values(out,built,target,compiler,source.stem,count,MARKER)
                assert values[:len(expected)]==expected,(target.name,profile,values,expected)
                config=native.machine(target,compiler);base=config['flashBase'];image=(out/(source.stem+'.bin')).read_bytes()
                addresses=values[len(expected):len(expected)+5]
                for (name,raw),address in zip(spec.items(),addresses):
                    offset=address-base
                    assert 0<=offset<=len(image)-len(raw),(name,'address outside image')
                    assert image[offset:offset+len(raw)]==raw,(name,'pointer points at incorrect data')
                tables=values[-2:]
                assert tables[0]%4==0 and tables[1]%4==0
                for address,size in zip(tables,(4,16)):
                    assert any(a<=address<address+size<=a+n for a,n in config['ramRegions']),('table outside RAM',tables)
                assert tables[0]+4<=tables[1] or tables[1]+16<=tables[0],('overlapping tables',tables)
                row[profile]={'binSha256':built['sha256'],'inputHashes':built['inputHashes'],'inputArtifacts':archive_inputs(compiler,built),'flashBytes':built['flashBinBytes'],'staticRamBytes':built['staticRamBytes'],
                    'checkedValues':len(expected),'flashBase':base,'descriptorPointers':dict(zip(spec,addresses)),
                    'ramTables':dict(zip(('USB_config_dsc_ptr','USB_string_dsc_ptr'),tables)),
                    'listingSha256':sha(out/(source.stem+'.lst'))}
            print(target.name,'unchanged USBdsc: all pointer destinations, table sizes and 155 descriptor bytes match in three profiles',flush=True)
        verify_snapshot(LEGACY.parent)
        rows=[r for t in report['targets'].values() for r in t.values()]
        report['summary']={'images':len(rows),'checkedValues':sum(r['checkedValues'] for r in rows),'descriptorBytesPerImage':sum(map(len,spec.values()))}
        report['status']='passed'
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:(ROOT/'reports/legacy-usb-table-investigation.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())

if __name__=='__main__':main()
