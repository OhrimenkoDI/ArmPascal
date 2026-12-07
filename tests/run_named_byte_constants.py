"""Local Char constants in Byte arrays: exhaustive codes and pinned USB data only."""
import json
import apc
import compare_targets as native
from compat.targets import TARGETS
from compat.corpus import verify_snapshot
from run_record_constants import validate
from run_record_layout import observe
from run_record_strings import native_values
from run_nvic import write,sha
from emulator_version import engine_info

ROOT=apc.ROOT;WORK=ROOT/'build/named-byte-constant-tests';MARKER=0x600D008A
LEGACY=ROOT/'legacy-snapshots/autonomy-20261206/ServoEEPROM/USBdsc.mpas'
LEGACY_SHA='7ce50223a5982d55b822b3e166b2397865ec8e390c43051a0e85067a2c6cb8bd'

def prepare():
    verify_snapshot(LEGACY.parent);assert sha(LEGACY)==LEGACY_SHA
    original=LEGACY.read_bytes().decode('ascii').replace('\r\n','\n')
    ranges=[(original.index('const USB_SELF_POWER'),original.index('// Constants consumed')),
            (original.index('const configDescriptor1'),original.index('type str1'))]
    extracted='\n'.join(original[a:b] for a,b in ranges)
    declarations='const AsciiCode:char=128;\n'+''.join('const ProbeCharCode'+str(i)+':char='+str(i)+';\n' for i in range(256))
    declarations+='const CopyHighCode:char=ProbeCharCode255;\nconst Codes:array[256]of byte=('+','.join('ProbeCharCode'+str(i) for i in range(256))+');\n'
    declarations+="const LiteralShort:array[3]of byte=('A',#0,255);\nconst NamedRange:array[7..10]of byte=(ProbeCharCode1,#0,'Z',CopyHighCode);\n"+extracted
    usb=bytes.fromhex('09 02 43 00 02 01 00 80 32 09 04 00 00 01 02 02 01 00 05 24 00 10 01 05 24 01 00 01 04 24 02 02 05 24 06 00 01 07 05 82 03 08 00 10 09 04 01 00 02 0A 00 00 00 07 05 01 02 40 00 00 07 05 81 02 40 00 00')
    assert len(usb)==67
    spec={'Codes':bytes(range(256)),'LiteralShort':bytes([65,0,255]),'NamedRange':bytes([1,0,90,255]),'configDescriptor1':usb}
    return declarations,spec,{'legacySha256':LEGACY_SHA,'extractedByteSha256':__import__('hashlib').sha256(extracted.encode()).hexdigest(),
        'rangesInNewlineNormalizedSource':ranges,'scope':'Exact two Char declarations and 67-byte configuration initializer. No pointer tables, USB routines, peripheral or protocol execution.'}

def inputs(declarations,spec,form):
    expected=[];body=['OutputIndex:=0;']
    for name,raw in spec.items():
        expected += [len(raw),*raw]
        body += [f'Results[OutputIndex]:=SizeOf({name});Inc(OutputIndex);Ptr:=@{name};',
            f'for I:=0 to {len(raw)-1} do begin Results[OutputIndex]:=Ptr^;Inc(Ptr);Inc(OutputIndex);end;']
    expected += [1,128,1,255]
    for expression in ['SizeOf(AsciiCode)','byte(AsciiCode)','NamedRange[7]','NamedRange[10]']:
        body += ['Results[OutputIndex]:='+expression+';Inc(OutputIndex);']
    body += [f'Results[OutputIndex]:=dword(@{name});Inc(OutputIndex);' for name in spec]
    count=len(expected)+len(spec);variables=f'var Results:array[0..{count}]of dword;Ptr:^byte;I,OutputIndex:word;\n'
    body='\n'.join(body)+f'\nResults[{count}]:=${MARKER:X};\n'
    if form=='program':
        source=write(WORK/'input/program/NamedByteProbe.mpas','program NamedByteProbe;\n'+declarations+variables+'begin\n'+body+'while true do;end.');units=[]
    else:
        unit=write(WORK/'input/unit/NamedByteWorker.mpas','unit NamedByteWorker;procedure Run;function ReadItem(Index:word):dword;implementation\n'+declarations+variables.replace('Results','Stored')+'procedure Run;begin\n'+body.replace('Results','Stored')+'end;function ReadItem(Index:word):dword;begin result:=Stored[Index];end;end.')
        source=write(WORK/'input/unit/NamedByteUnitProbe.mpas',f'program NamedByteUnitProbe;uses NamedByteWorker;var Results:array[0..{count}]of dword;I:word;begin Run;for I:=0 to {count-1} do Results[I]:=ReadItem(I);Results[{count}]:=${MARKER:X};while true do;end.');units=[unit]
    return source,units,expected,count

def main():
    tracked=['tests/run_named_byte_constants.py','tests/test_named_byte_constants.py','compat/byte_constants.py','compat/record_constants.py','compat/records.py','compat/strings.py','compat/frontend.py','compat/arrays.py','compat/ascii.py','compat/capacities.py','compat/callback_project.py','compat/scoped_aliases.py','compat/runtime/MikroTypes.pas','compat/armbuild.py','apc.py','tests/run_record_constants.py','tests/run_record_layout.py','tests/run_record_strings.py']
    report={'status':'running','hardwareTested':False,'scope':'Actual ARM byte loads from protected Flash; all 256 local Char codes, capacity shorthand, nonzero array bounds and pinned 67-byte USB initializer. No USB execution.',
        'sourceHashes':{p:sha(ROOT/p) for p in tracked},'fpcSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),'emulator':engine_info(),'targets':{},'rejections':[]}
    output=ROOT/'reports/named-byte-constant-tests.json'
    try:
        declarations,spec,report['extraction']=prepare();report['specification']={n:b.hex() for n,b in spec.items()}
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target);group={};report['targets'][target.name]=group
            for form in ('program','unit'):
                source,units,expected,count=inputs(declarations,spec,form);row={};group[form]=row
                out,built=native.build_native(compiler,target,source,units)
                values=native_values(out,built,target,compiler,source.stem,count,MARKER)
                checked=validate(out,source,native.machine(target,compiler)['flashBase'],values,spec,expected)
                row['native']={'binSha256':built['sha256'],'inputHashes':built['inputHashes'],'flashBytes':built['flashBinBytes'],'staticRamBytes':built['staticRamBytes'],**checked}
                for profile in ('debug','release'):
                    out=WORK/target.name/form/profile;built=apc.build(source,units,out,profile,target=target.name)
                    values,stats=observe(out,source.stem,count,MARKER,target)
                    checked=validate(out,source,target.flash_base,values,spec,expected)
                    row[profile]={'binSha256':built['sha256'],'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'execution':stats,**checked}
                print(target.name,form,len(expected),'named Char/Byte values and four Flash arrays match',flush=True)
        for statement in ('B[0]:=2;','Touch(B[0]);'):
            source=write(WORK/'negative/Readonly.mpas','program Readonly;const C:char=128;B:array[1]of byte=(C);procedure Touch(var V:byte);begin V:=0;end;begin '+statement+'while true do;end.')
            out=WORK/'negative'/str(len(report['rejections']))
            try:apc.build(source,[],out,'release',target='STM32F401CC')
            except RuntimeError as exc:
                assert " Error: Can't assign values to const variable" in str(exc),str(exc)
                assert not (out/'build-result.json').exists()
                report['rejections'].append({'statement':statement,'diagnostic':str(exc)})
            else:raise AssertionError('Mutable typed constant accepted')
        imported=write(WORK/'negative/ImportedChar.mpas','unit ImportedChar;const OutsideCode:char=7;implementation end.')
        source=write(WORK/'negative/NoGuess.mpas','program NoGuess;uses ImportedChar;const B:array[1]of byte=(OutsideCode);begin while true do;end.')
        try:apc.build(source,[imported],WORK/'negative/imported','release',target='STM32F401CC')
        except RuntimeError as exc:
            assert ' Error: Illegal expression' in str(exc),str(exc)
            assert not (WORK/'negative/imported/build-result.json').exists()
            report['rejections'].append({'statement':'Unverified imported Char constant','diagnostic':str(exc)})
        else:raise AssertionError('Imported Char value guessed')
        verify_snapshot(LEGACY.parent)
        builds=[b for target in report['targets'].values() for form in target.values() for b in form.values()]
        report['summary']={'images':len(builds),'nativeImages':12,'armPascalImages':24,'checkedValues':sum(b['checkedValues'] for b in builds),'readOnlyRejections':2,'unverifiedImportRejections':1}
        report['status']='passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:output.write_bytes((json.dumps(report,indent=2)+'\n').encode())

if __name__=='__main__':main()
