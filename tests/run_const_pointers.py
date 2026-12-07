"""Readonly Char pointers: full code execution, independent bytes and negative builds."""
import json
from datetime import datetime,timezone
from unittest.mock import patch
import apc
import run_record_layout as layout
from compat.targets import TARGETS
from run_nvic import write,sha
from emulator_version import engine_info
from unicorn import UC_HOOK_MEM_READ
from investigate_legacy_usb_tables import prepare as legacy_prepare,LEGACY,LEGACY_SHA
from compat.corpus import verify_snapshot

ROOT=apc.ROOT;WORK=ROOT/'build/const-pointer-tests';MARKER=0x600D008F

def observe(out,name,count,marker,target,spans):
    reads=[];original=layout.Uc
    def factory(*args,**kwargs):
        cpu=original(*args,**kwargs)
        def read(uc,access,address,size,value,user):
            if target.flash_base<=address<target.flash_base+target.flash_bytes:reads.append((address,size))
        set_model=cpu.ctl_set_cpu_model
        def model(value):
            set_model(value);cpu.hook_add(UC_HOOK_MEM_READ,read)
        cpu.ctl_set_cpu_model=model
        return cpu
    with patch.object(layout,'Uc',factory):values,stats=layout.observe(out,name,count,marker,target)
    summary=[]
    for index,length,expected_reads in spans:
        address=values[index];image=(out/(name+'.bin')).read_bytes()
        assert target.flash_base<=address<address+length<=target.flash_base+len(image)
        touched=[(a,n) for a,n in reads if address<=a<address+length]
        assert len(touched)==expected_reads,(name,index,len(touched),expected_reads)
        assert all(n==1 for a,n in touched),(name,'pointee load is not byte-wide')
        summary.append({'address':address,'bytes':length,'byteLoads':len(touched)})
    stats['readonlyFlashReads']=summary
    return values,stats

def inputs(form):
    data='const FlashBytes:array[256]of byte=('+','.join(map(str,range(256)))+');\n'
    storage='var Table:array[3..5]of ^const char;RamData:array[4]of byte;\n'
    expected=[4,12,*range(256),255,255,128,4,1,0,77]
    count=len(expected)+3
    variables=f'var Ptr:^const char;Results:array[0..{count}]of dword;I,OutputIndex:word;\n'
    body='''begin
  RamData[0]:=255;RamData[1]:=128;
  Table[3]:=^const char(@FlashBytes);Table[4]:=@RamData;Table[5]:=Table[3];
  Results[0]:=SizeOf(Ptr);Results[1]:=SizeOf(Table);OutputIndex:=2;
  Ptr:=Table[5];
  for I:=0 to 255 do begin Results[OutputIndex]:=byte(Ptr^);Inc(OutputIndex);Inc(Ptr);end;
  Dec(Ptr);Results[OutputIndex]:=byte(Ptr^);Inc(OutputIndex);
  Ptr:=Table[4];Results[OutputIndex]:=byte(Ptr^);Inc(OutputIndex);
  Inc(Ptr);Results[OutputIndex]:=byte(Ptr^);Inc(OutputIndex);
  Results[OutputIndex]:=dword(@Table[4])-dword(@Table[3]);Inc(OutputIndex);
  Results[OutputIndex]:=dword(Ptr)-dword(@RamData);Inc(OutputIndex);
  Results[OutputIndex]:=dword(Table[3])-dword(@FlashBytes);Inc(OutputIndex);
  RamData[0]:=77;Ptr:=@RamData;Results[OutputIndex]:=byte(Ptr^);Inc(OutputIndex);
  Results[OutputIndex]:=dword(Table[3]);Inc(OutputIndex);
  Results[OutputIndex]:=dword(@Table);Inc(OutputIndex);
  Results[OutputIndex]:=dword(Ptr);Inc(OutputIndex);
'''+f'Results[{count}]:=${MARKER:X};while true do;end.'
    if form=='program':
        source=write(WORK/'input/program/ConstPointerProbe.mpas','program ConstPointerProbe;\n'+data+storage+variables+body);units=[]
    else:
        unit=write(WORK/'input/unit/PointerStorage.mpas','unit PointerStorage;\n'+data+storage+'implementation end.')
        source=write(WORK/'input/unit/ConstPointerUnitProbe.mpas','program ConstPointerUnitProbe;uses PointerStorage;\n'+variables+body);units=[unit]
    return source,units,expected,count

def negatives():
    cases=[('store','Ptr^:=0;','Argument cannot be assigned to'),
           ('var','Touch(Ptr^);',"Can't take the address of constant expressions"),
           ('loss','Other:=Ptr;','Incompatible types'),
           ('array_store','Table[0]^:=0;','Argument cannot be assigned to'),
           ('array_var','Touch(Table[0]^);',"Can't take the address of constant expressions"),
           ('array_loss','Other:=Table[0];','Incompatible types'),
           ('address','Other:=@Ptr^;','MP026'),
           ('cast','Other:=System.PByte(Ptr);','MP026'),
           ('paren_cast','Other:=System.PByte((Ptr));','MP026'),
           ('private','Ptr.FAddress:=@FlashBytes;','MP026')]
    rows=[]
    for name,statement,diagnostic in cases:
        source=write(WORK/'negative'/('No'+name+'.mpas'),'program No'+name+';const FlashBytes:array[1]of byte=(1);var Ptr:^const char;Table:array[1]of ^const char;Other:^byte;procedure Touch(var X:char);begin X:=0;end;begin Ptr:=@FlashBytes;Table[0]:=Ptr;'+statement+'while true do;end.')
        out=WORK/'negative'/name
        try:apc.build(source,[],out,'release',target='STM32F401CC')
        except (ValueError,RuntimeError) as exc:
            assert diagnostic in str(exc),(name,str(exc))
            assert not (out/'build-result.json').exists()
            rows.append({'case':name,'statement':statement,'sourceSha256':sha(source),'diagnostic':str(exc)})
        else:raise AssertionError(name+' accepted unsafe readonly operation')
    return rows

def main():
    tracked=['tests/run_const_pointers.py','tests/test_const_pointers.py','compat/const_pointers.py','compat/runtime/APCConstPointers.pas','compat/frontend.py','compat/arrays.py','compat/record_constants.py','compat/byte_constants.py','compat/strings.py','compat/string_project.py','compat/callback_project.py','compat/capacities.py','compat/armbuild.py','apc.py','tests/run_record_layout.py','tests/investigate_legacy_usb_tables.py','tests/run_record_constants.py','tests/run_named_byte_constants.py']
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
        'scope':'Production readonly-pointer lowering on six CPU profiles, program and imported tables, all 256 codes, mutable RAM views, negative escape checks; full unchanged Servo USBdsc address setup and descriptor data only. No USB runtime/peripheral.',
        'sourceHashes':{p:sha(ROOT/p) for p in tracked},'fpcSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),'emulator':engine_info(),'targets':{},'legacy':{},'rejections':[]}
    try:
        legacy,spec,expected_legacy,legacy_count=legacy_prepare()
        native=json.loads((ROOT/'reports/legacy-usb-table-investigation.json').read_bytes())
        assert native['status']=='passed' and native['wrapperSha256']==sha(legacy) and native['legacyUnitSha256']==LEGACY_SHA
        report['nativeReferenceSha256']=sha(ROOT/'reports/legacy-usb-table-investigation.json');report['legacyUnitSha256']=LEGACY_SHA
        for target in TARGETS.values():
            rows={};report['targets'][target.name]=rows
            for form in ('program','unit'):
                source,units,expected,count=inputs(form);rows[form]={}
                for profile in ('debug','release'):
                    out=WORK/target.name/form/profile;built=apc.build(source,units,out,profile,target=target.name)
                    values,stats=observe(out,source.stem,count,MARKER,target,[(len(expected),256,257)])
                    assert values[:len(expected)]==expected,(target.name,form,profile,values)
                    image=(out/(source.stem+'.bin')).read_bytes();address=values[len(expected)]
                    assert image[address-target.flash_base:address-target.flash_base+256]==bytes(range(256))
                    for address in values[-2:]:assert target.ram_base<=address<target.ram_base+target.ram_bytes
                    assert values[-2]%4==0
                    rows[form][profile]={'binSha256':built['sha256'],'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'checkedValues':len(expected),'sourceSha256':sha(source),'execution':stats}
            report['legacy'][target.name]={}
            for profile in ('debug','release'):
                out=WORK/target.name/'legacy'/profile;built=apc.build(legacy,[LEGACY],out,profile,target=target.name)
                spans=[(len(expected_legacy)+i,len(raw),len(raw)) for i,raw in enumerate(spec.values())]
                values,stats=observe(out,legacy.stem,legacy_count,0x600D008D,target,spans)
                assert values[:len(expected_legacy)]==expected_legacy,(target.name,profile,values)
                image=(out/(legacy.stem+'.bin')).read_bytes()
                for address,raw in zip(values[len(expected_legacy):],spec.values()):assert image[address-target.flash_base:address-target.flash_base+len(raw)]==raw
                for address,size in zip(values[-2:],(4,16)):
                    assert address%4==0 and target.ram_base<=address<address+size<=target.ram_base+target.ram_bytes
                assert values[-2]+4<=values[-1] or values[-1]+16<=values[-2]
                report['legacy'][target.name][profile]={'binSha256':built['sha256'],'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'checkedValues':len(expected_legacy),'flashPointers':values[len(expected_legacy):-2],'ramTables':values[-2:],'execution':stats}
            print(target.name,'readonly pointers and complete unchanged USBdsc match in Debug/Release',flush=True)
        report['rejections']=negatives();verify_snapshot(LEGACY.parent)
        rows=[r for t in report['targets'].values() for f in t.values() for r in f.values()]+[r for t in report['legacy'].values() for r in t.values()]
        report['summary']={'images':len(rows),'pointerImages':24,'legacyUnitImages':12,'checkedValues':sum(r['checkedValues'] for r in rows),'negativeBuilds':len(report['rejections'])}
        report['status']='passed'
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:(ROOT/'reports/const-pointer-tests.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
if __name__=='__main__':main()
