"""Exhaustive Char-buffer to source-local Byte value parameter ARM probe."""
import json
from pathlib import Path
import compare_targets as native
from compat.targets import TARGETS
from run_record_layout import observe
from run_record_strings import native_values
from emulator_version import engine_info
import apc

ROOT=native.ROOT
WORK=ROOT/'build/char-call-tests'
MARKER=0x600D0065
EXPECTED=[x for i in range(256) for x in (i,255-i,i)]


def prepare(unit=False):
    code='''var Results:array[0..768]of dword;OutputIndex,I:word;
BufferZero:array[0..1]of char;BufferOffset:array[2..3]of char;
procedure Receive(brw:byte);
begin Results[OutputIndex]:=brw;Inc(OutputIndex);end;
procedure Pair(leftByte,rightByte:byte);
begin Receive(leftByte);Receive(rightByte);end;
procedure Run;
begin
  OutputIndex:=0;I:=0;
  while I<256 do begin
    BufferZero[0]:=Char(I);BufferOffset[2]:=Char(255-I);
    Receive(BufferZero[0]);Pair(BufferOffset[2],BufferZero[0]);Inc(I);
  end;
  Results[768]:=$600D0065;
end;
'''
    # Explicit Char(expression) is outside the adapter's bounded store grammar.
    code=code.replace('BufferOffset[2]:=Char(255-I);','J:=255-I;BufferOffset[2]:=Char(J);').replace('OutputIndex,I:word','OutputIndex,I,J:word')
    directory=WORK/('unit-inputs' if unit else 'program-inputs');directory.mkdir(parents=True,exist_ok=True)
    if unit:
        # Results stay in the main program for the existing binary observers.
        main='''program CharCallProbe;
uses CharCallWorker;
var Results:array[0..768]of dword;I:word;
begin Run();I:=0;while I<768 do begin Results[I]:=ReadItem(I);Inc(I);end;
Results[768]:=$600D0065;while true do;end.
'''
        code=code.replace('Results','Stored')
        arrays='BufferZero:array[0..1]of char;BufferOffset:array[2..3]of char;'
        code=code.replace(arrays,'')
        store=directory/'CharCallStorage.mpas'
        store.write_bytes(('unit CharCallStorage;\nvar '+arrays+'\nimplementation\nend.\n').replace('\n','\r\n').encode('ascii'))
        worker='unit CharCallWorker;\nuses CharCallStorage;\nprocedure Run;\nfunction ReadItem(idx:word):dword;\nprocedure Receive(brw:byte);\nimplementation\n'+code+'function ReadItem(idx:word):dword;begin result:=Stored[idx];end;\nend.\n'
        path=directory/'CharCallWorker.mpas';path.write_bytes(worker.replace('\n','\r\n').encode('ascii'));units=[store,path]
    else:main='program CharCallProbe;\n'+code+'begin Run();while true do;end.\n';units=[]
    path=directory/'CharCallProbe.mpas';path.write_bytes(main.replace('\n','\r\n').encode('ascii'))
    return path,units


def main(native_only=False):
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),'targets':{},
        'expected':EXPECTED,'scope':'All 256 ordinal values, direct local Byte value procedures, grouped parameters, zero/nonzero Char array bounds; program and unit interface/body.'}
    tracked=['tests/run_char_calls.py','compat/char_calls.py','compat/strings.py','compat/string_project.py','compat/callback_project.py','compat/frontend.py','apc.py','tests/run_record_layout.py','tests/run_record_strings.py']
    report['sourceHashes']={p:native.sizes.sha(ROOT/p) for p in tracked if (ROOT/p).exists()}
    try:
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target);row=report['targets'][target.name]={}
            for variant in ('program','unit'):
                source,units=prepare(variant=='unit');entry=row[variant]={}
                out,built=native.build_native(compiler,target,source,units)
                vals=native_values(out,built,target,compiler,source.stem,len(EXPECTED),MARKER)
                assert vals==EXPECTED,(target.name,variant,'native',vals[:18])
                entry['native']={'binSha256':built['sha256'],'flashBytes':built['flashBinBytes'],'staticRamBytes':built['staticRamBytes'],'observations':len(vals),'inputs':built['inputHashes']}
                if not native_only:
                    for profile in ('debug','release'):
                        out=WORK/target.name/variant/profile
                        built=apc.build(source,units,out,profile,target=target.name)
                        vals,stats=observe(out,source.stem,len(EXPECTED),MARKER,target)
                        assert vals==EXPECTED,(target.name,variant,profile,vals[:18])
                        entry[profile]={'binSha256':built['sha256'],'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'observations':len(vals),'execution':stats}
            print(target.name,'all 256 Char values pass',flush=True)
        if not native_only:
            from compat.frontend import CompatibilityError
            bad=WORK/'BadCall.mpas'
            bad.write_bytes(b'program BadCall;\r\nvar Buffer:array[0..1]of char;\r\nbegin Unknown(Buffer[0]);end.\r\n')
            out=WORK/'STM32F401RC/program/release'
            assert (out/'build-result.json').exists()
            try:apc.build(bad,[],out,'release',target='STM32F401RC')
            except CompatibilityError as exc:
                assert exc.code=='MP016' and exc.line==3,(exc.code,exc.line)
                assert not (out/'build-result.json').exists()
                report['negative']={'code':exc.code,'line':exc.line,'staleMarkerRemoved':True}
            else:raise AssertionError('Unknown Byte signature accepted')
        report['status']='native-passed' if native_only else 'passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/char-call-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    import sys
    main('--native-only' in sys.argv)
