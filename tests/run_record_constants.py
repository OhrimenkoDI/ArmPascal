"""Positional record constants: exact Flash bytes, native observations and real ARM reads."""
import json,struct
from pathlib import Path
import apc
import compare_targets as native
from compat.targets import TARGETS
from compat.corpus import verify_snapshot
from run_record_layout import observe
from run_record_strings import native_values
from run_nvic import write,sha
from emulator_version import engine_info

ROOT=apc.ROOT;WORK=ROOT/'build/record-constant-tests';MARKER=0x600D0089
LEGACY=ROOT/'legacy-snapshots/autonomy-20261206/ServoEEPROM/USBdsc.mpas'
LEGACY_SHA='7ce50223a5982d55b822b3e166b2397865ec8e390c43051a0e85067a2c6cb8bd'

def prepare():
    verify_snapshot(LEGACY.parent);assert sha(LEGACY)==LEGACY_SHA
    original=LEGACY.read_bytes().decode('ascii').replace('\r\n','\n')
    ranges=[(original.index('const USB_VENDOR_ID'),original.index('const USB_SELF_POWER')),
        (original.index('type hid_report_descriptor'),original.index('// 67 bytes:')),
        (original.index('type str1'),original.index('var USB_config_dsc_ptr'))]
    extracted='\n'.join(original[a:b] for a,b in ranges)
    declarations='''const AsciiCode:char=128;
type TBase=record Head:byte;W:word;D:dword;Ch:char;Raw:array[2]of char;end;
const Base:TBase=(7,$1122,$33445566,'Z',(0,255));
type TWrap=record Before:byte;Body:TBase;After:word;end;
const Wrapped:TWrap=(9,(7,$1122,$33445566,'Z',(0,255)),$7788);
type TNumbers=record A:short;B:byte;C:integer;D:word;E:dword;F:longint;end;
const Numbers:TNumbers=(-128,255,-32768,65535,$FFFFFFFF,-2147483648);
type TGroup=record A,B:word;Codes:array[3..4]of word;end;
const Grouped:TGroup=(1,2,('O',#255));
'''+extracted
    base=bytes.fromhex('07 00 22 11 66 55 44 33 5A 00 FF 00')
    wrapped=bytes([9,0,0,0])+base+bytes.fromhex('88 77 00 00')
    numbers=bytes.fromhex('80 FF 00 80 FF FF 00 00 FF FF FF FF 00 00 00 80')
    spec={'Base':base,'Wrapped':wrapped,'Numbers':numbers,'Grouped':struct.pack('<4H',1,2,79,255),
        'hid_rpt_desc':bytes(2),'device_dsc':bytes.fromhex('12 01 00 02 02 00 00 40 BC 2D 02 04 00 01 01 02 03 01'),
        'strd1':bytes.fromhex('04 03 09 04')}
    for name,value in [('strd2','Okhrimenko'),('strd3','ServoEEPROM VCP'),('strd4','F401-CDC-00001')]:
        raw=value.encode('utf-16le');spec[name]=bytes([len(raw)+2,3])+raw
    packed=declarations+'\ntype TPacked=packed record Head:byte;W:word;D:dword;Ch:char;Raw:array[2]of char;end;\nconst PackedValue:TPacked=(7,$1122,$33445566,\'Z\',(0,255));\n'
    return declarations,packed,spec,{'legacySha256':LEGACY_SHA,'extractedByteSha256':__import__('hashlib').sha256(extracted.encode()).hexdigest(),
        'rangesInNewlineNormalizedSource':ranges,'scope':'Exact descriptor declarations/initializers and two required ID constants. Excludes configuration Byte array, pointer tables, USB routines and hardware.'}

def inputs(declarations,spec,form):
    expected=[];body=['OutputIndex:=0;']
    for name,raw in spec.items():
        expected += [len(raw),*raw]
        body += [f'Results[OutputIndex]:=SizeOf({name});Inc(OutputIndex);Ptr:=@{name};',
            f'for I:=0 to {len(raw)-1} do begin Results[OutputIndex]:=Ptr^;Inc(Ptr);Inc(OutputIndex);end;']
    expected.append(128);body += ['Results[OutputIndex]:=byte(AsciiCode);Inc(OutputIndex);']
    body += [f'Results[OutputIndex]:=dword(@{name});Inc(OutputIndex);' for name in spec]
    count=len(expected)+len(spec)
    variables=f'var Results:array[0..{count}]of dword;Ptr:^byte;I,OutputIndex:word;\n'
    body='\n'.join(body)+f'\nResults[{count}]:=${MARKER:X};\n'
    if form!='unit':
        name='PackedConstProbe' if form=='packed' else 'RecordConstProbe'
        source=write(WORK/'input'/form/(name+'.mpas'),'program '+name+';\n'+declarations+variables+'begin\n'+body+'while true do;end.');units=[]
    else:
        unit=write(WORK/'input/unit/RecordConstWorker.mpas','unit RecordConstWorker;procedure Run;function ReadItem(Index:word):dword;implementation\n'+declarations+variables.replace('Results','Stored')+'procedure Run;begin\n'+body.replace('Results','Stored')+'end;function ReadItem(Index:word):dword;begin result:=Stored[Index];end;end.')
        source=write(WORK/'input/unit/RecordConstUnitProbe.mpas',f'program RecordConstUnitProbe;uses RecordConstWorker;var Results:array[0..{count}]of dword;I:word;begin Run;for I:=0 to {count-1} do Results[I]:=ReadItem(I);Results[{count}]:=${MARKER:X};while true do;end.')
        units=[unit]
    return source,units,expected,count

def validate(out,source,flash_base,values,spec,expected):
    assert values[:len(expected)]==expected,[(i,a,b) for i,(a,b) in enumerate(zip(values,expected)) if a!=b][:15]
    addresses=values[len(expected):];assert len(addresses)==len(spec)
    image=(out/(source.stem+'.bin')).read_bytes()
    for address,(name,raw) in zip(addresses,spec.items()):
        assert flash_base<=address<address+len(raw)<=flash_base+len(image),(name,'Constant is not in Flash',hex(address))
        assert image[address-flash_base:address-flash_base+len(raw)]==raw,(name,'Data bytes differ')
    return {'checkedValues':len(expected),'flashBase':flash_base,'flashAddresses':dict(zip(spec,addresses))}

def main():
    tracked=['tests/run_record_constants.py','tests/test_record_constants.py','compat/record_constants.py','compat/records.py','compat/strings.py','compat/frontend.py','compat/arrays.py','compat/chararrays.py','compat/ascii.py','compat/runtime/MikroTypes.pas','compat/armbuild.py','apc.py','tests/run_record_layout.py','tests/run_record_strings.py']
    report={'status':'running','hardwareTested':False,'scope':'Actual ARM loads from read-only Flash data; native constants compared with independent expected field/padding bytes. No USB, peripheral or hardware claim.',
        'sourceHashes':{p:sha(ROOT/p) for p in tracked},'fpcSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),'emulator':engine_info(),'targets':{},'rejections':[]}
    output=ROOT/'reports/record-constant-tests.json'
    try:
        declarations,packed,spec,extraction=prepare();report['extraction']=extraction
        report['specification']={name:raw.hex() for name,raw in spec.items()}
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target);group={};report['targets'][target.name]=group
            for form in ('program','unit','packed'):
                selected=dict(spec)
                if form=='packed':selected['PackedValue']=bytes.fromhex('07 22 11 66 55 44 33 5A 00 FF 00')
                source,units,expected,count=inputs(packed if form=='packed' else declarations,selected,form)
                row={};group[form]=row
                if form!='packed':
                    out,built=native.build_native(compiler,target,source,units)
                    values=native_values(out,built,target,compiler,source.stem,count,MARKER)
                    checked=validate(out,source,native.machine(target,compiler)['flashBase'],values,selected,expected)
                    row['native']={'binSha256':built['sha256'],'inputHashes':built['inputHashes'],'flashBytes':built['flashBinBytes'],'staticRamBytes':built['staticRamBytes'],**checked}
                for profile in ('debug','release'):
                    out=WORK/target.name/form/profile;built=apc.build(source,units,out,profile,target=target.name)
                    values,stats=observe(out,source.stem,count,MARKER,target)
                    checked=validate(out,source,target.flash_base,values,selected,expected)
                    row[profile]={'binSha256':built['sha256'],'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'execution':stats,**checked}
                print(target.name,form,'constant bytes/Flash addresses matched',flush=True)
        for statement in ('C.A:=2;','Inc(C.A);','Touch(C);'):
            source=write(WORK/'negative/Readonly.mpas','program Readonly;type T=record A:word;end;const C:T=(1);procedure Touch(var V:T);begin V.A:=0;end;begin '+statement+'while true do;end.')
            try:apc.build(source,[],WORK/'negative'/str(len(report['rejections'])),'release',target='STM32F401CC')
            except RuntimeError as exc:
                assert " Error: Can't assign values to const variable" in str(exc),str(exc)
                assert not (WORK/'negative'/str(len(report['rejections']))/'build-result.json').exists()
                report['rejections'].append({'statement':statement,'diagnostic':str(exc)})
            else:raise AssertionError('Mutable typed constant accepted: '+statement)
        verify_snapshot(LEGACY.parent)
        builds=[b for target in report['targets'].values() for form in target.values() for b in form.values()]
        report['summary']={'images':len(builds),'nativeImages':12,'armPascalImages':36,'checkedValues':sum(b['checkedValues'] for b in builds),'readOnlyRejections':len(report['rejections'])}
        report['status']='passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:output.write_bytes((json.dumps(report,indent=2)+'\n').encode())

if __name__=='__main__':main()
