"""Direct imported storage: actual ARM execution, visibility and stale-output guards."""
import json
from pathlib import Path
import compare_targets as native
from compat.targets import TARGETS
from compat.frontend import CompatibilityError
from run_record_layout import observe
from run_record_strings import native_values
from emulator_version import engine_info
import apc

ROOT=native.ROOT
WORK=ROOT/'build/string-import-tests'
MARKER=0x600D0064
EXPECTED=[17,18,51,8,7,*b'OKVal: 1234ABCD\r\n!\0',65,255,255,0,0,0,0,0,2,5,79,75,0,0,0]


def prepare():
    sources={
        'uImportedStore':'''unit uImportedStore;
const LabelText:string[4]='OK';
var StrRegRab:string[50];SharedBuffer:array[2..8]of char;
procedure ResetState;
function HiddenLength:dword;
implementation
var Hidden:string[8];
procedure ResetState;
begin Hidden:='PRIVATE';StrRegRab:='';SharedBuffer:='';end;
function HiddenLength:dword;
begin result:=Length(Hidden);end;
end.
''',
        'uImportedWorker':'''unit uImportedWorker;
uses uImportedStore;
function RunImported:dword;
implementation
function RunImported:dword;
var Temp:string[50];C:char;
begin
  LongWordToHex($1234ABCD,StrRegRab);
  StrRegRab:='Val: '+StrRegRab+#13+#10;
  SharedBuffer:='AB';SharedBuffer[4]:=Char(255);SharedBuffer[5]:=0;
  C:=SharedBuffer[4];SharedBuffer[3]:=C;
  Temp:=LabelText;Temp:=Temp+StrRegRab;StrRegRab:=Temp;
  result:=Length(StrRegRab);
end;
end.
''',
        'uImportedMutator':'''unit uImportedMutator;
uses uImportedStore;
procedure AppendMark;
implementation
procedure AppendMark;
begin StrRegRab:=StrRegRab+'!';end;
end.
''',
        'StringImportProbe':'''program StringImportProbe;
uses uImportedStore,uImportedWorker,uImportedMutator;
var Results:array[0..COUNT]of dword;ResultIndex,I:word;Ptr:^byte;
begin
  ResetState();Results[0]:=RunImported();AppendMark();
  Results[1]:=Length(StrRegRab);Results[2]:=SizeOf(StrRegRab);
  Results[3]:=SizeOf(SharedBuffer);Results[4]:=HiddenLength();
  ResultIndex:=5;Ptr:=@StrRegRab;I:=0;
  while I<19 do begin Results[ResultIndex]:=Ptr^;Inc(Ptr);Inc(I);Inc(ResultIndex);end;
  I:=2;while I<10 do begin Results[ResultIndex]:=Byte(SharedBuffer[I]);Inc(I);Inc(ResultIndex);end;
  Results[ResultIndex]:=Length(LabelText);Inc(ResultIndex);
  Results[ResultIndex]:=SizeOf(LabelText);Inc(ResultIndex);
  Ptr:=@LabelText;I:=0;
  while I<5 do begin Results[ResultIndex]:=Ptr^;Inc(Ptr);Inc(I);Inc(ResultIndex);end;
  Results[COUNT]:=$600D0064;
  while true do;
end.
'''.replace('COUNT',str(len(EXPECTED))),
    }
    paths={}
    for name,text in sources.items():
        p=WORK/'inputs'/(name+'.mpas');p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(text.replace('\n','\r\n').encode('ascii'));paths[name]=p
    return paths['StringImportProbe'],[paths[n] for n in ('uImportedStore','uImportedWorker','uImportedMutator')]


def main():
    main,units=prepare()
    tracked=[Path(__file__),ROOT/'compat/string_project.py',ROOT/'compat/strings.py',ROOT/'compat/frontend.py',
        ROOT/'compat/callback_project.py',ROOT/'apc.py',ROOT/'tests/run_record_layout.py',ROOT/'tests/run_record_strings.py']
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
        'scope':'Three source units: exported mutable string[50], nonzero-based Char buffer and read-only constant, private string via accessor, cross-unit formatting/concat/typed Char and pointer reads. Native matches, FPC implementation USES extension, negative visibility guards. Not full Dev1585/peripheral support.',
        'sourceHashes':{str(p.relative_to(ROOT)):native.sizes.sha(p) for p in tracked},
        'inputHashes':{p.name:native.sizes.sha(p) for p in [main,*units]},
        'fpcSha256':native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
        'expected':EXPECTED,'targets':{},'negative':[]}
    try:
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target)
            out,built=native.build_native(compiler,target,main,units,libraries=['__Lib_String.emcl'])
            values=native_values(out,built,target,compiler,main.stem,len(EXPECTED),MARKER)
            assert values==EXPECTED,(target.name,'native',values,EXPECTED)
            row=report['targets'][target.name]={'native':{'values':values,'binSha256':built['sha256'],
                'flashBytes':built['flashBinBytes'],'staticRamBytes':built['staticRamBytes'],'inputs':built['inputHashes']},'profiles':{}}
            for profile in ['debug','release']:
                out=WORK/target.name/profile
                built=apc.build(main,list(reversed(units)),out,profile,target=target.name)
                values,stats=observe(out,main.stem,len(EXPECTED),MARKER,target)
                assert values==EXPECTED,(target.name,profile,values,EXPECTED)
                row['profiles'][profile]={'values':values,'execution':stats,'binSha256':built['sha256'],
                    'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes']}
                extension=WORK/'implementation-inputs'/units[1].name
                extension.parent.mkdir(parents=True,exist_ok=True)
                text=units[1].read_text(encoding='ascii').replace('uses uImportedStore;\n','')
                text=text.replace('implementation\n','implementation\nuses uImportedStore;\n')
                extension.write_bytes(text.replace('\n','\r\n').encode('ascii'))
                alternate=WORK/target.name/('implementation-'+profile)
                alt=apc.build(main,[units[0],extension,units[2]],alternate,profile,target=target.name)
                vals,stats=observe(alternate,main.stem,len(EXPECTED),MARKER,target)
                assert vals==EXPECTED
                row['profiles'][profile]['implementationUses']={'values':vals,'execution':stats,
                    'binSha256':alt['sha256'],'sourceSha256':native.sizes.sha(extension)}
            print(target.name,len(EXPECTED),'imported storage observations pass',flush=True)
        # A failed transfer must remove a previously successful build marker.
        rejected=WORK/'inputs/StringImportBad.mpas'
        rejected.write_bytes(b'program StringImportBad;\r\nuses uImportedWorker;\r\nbegin StrRegRab:=\'FAIL\';end.\r\n')
        out=WORK/'STM32F401RC/release'
        assert (out/'build-result.json').exists()
        try:apc.build(rejected,units,out,'release',target='STM32F401RC')
        except CompatibilityError as exc:
            assert exc.code=='MP016' and exc.line==3,(exc.code,exc.line)
            assert not (out/'build-result.json').exists()
            report['negative'].append({'case':'transitive global string','code':exc.code,'line':exc.line,'staleMarkerRemoved':True})
        else:raise AssertionError('Transitive storage accepted')
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/string-import-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':main()
