"""Verify direct and imported sbit aliases for ordinary F767 RAM."""
import json
from pathlib import Path
import re
import sys
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import apc
import arm_emulator as emulator
from compat.corpus import verify_snapshot
from compat.frontend import CompatibilityError
from compat.rtl import sha
from compat.targets import get_target
import compare_targets as native
from run_record_strings import native_values
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, Uc


ROOT=apc.ROOT
WORK=ROOT/'build/ordinary-ram-sbit'
TARGET=get_target('STM32F767ZI')
MARKER=0x600D0087
START=0x80000010
WRITES=[START,START|1,17]
DIRECT='''program OrdinaryRAMBit;
var AllBits:DWord; Low:sbit at AllBits.0; High:sbit at AllBits.31; Chain:sbit at Low;
Results:array[0..4] of DWord;
begin AllBits:=0x80000010; Results[0]:=High; Results[1]:=Low;
Chain:=1; High:=0; Results[2]:=AllBits; Results[3]:=Chain; Results[4]:=0x600D0087; while true do;end.
'''
UNIT='''unit FlagStore;
var AllBits:LongWord; FlagLow:sbit at AllBits.0; FlagHigh:sbit at AllBits.31;
procedure Seed;
function RawBits:DWord;
implementation
procedure Seed;
begin AllBits:=0x80000010; end;
function RawBits:DWord;
begin Result:=AllBits; end;
end.
'''
IMPORTED='''program ImportedRAMBit;
uses FlagStore;
var AllBits:DWord; Results:array[0..4] of DWord;
begin
  AllBits:=23; Seed();
  Results[0]:=FlagHigh;
  FlagLow:=1; FlagHigh:=0;
  Results[1]:=RawBits(); Results[2]:=FlagLow; Results[3]:=AllBits;
  Results[4]:=0x600D0087; while true do;
end.
'''


def write(folder, name, text):
    folder.mkdir(parents=True,exist_ok=True)
    path=folder/(name+'.mpas')
    path.write_bytes(text.replace('\n','\r\n').encode('ascii'))
    return path


def native_probe(source):
    native.WORK=WORK/'native'
    compiler=native.prepare_native(TARGET)
    out,built=native.build_native(compiler,TARGET,source,[])
    values=native_values(out,built,TARGET,compiler,source.stem,4,MARKER)
    assert values==[1,0,17,1]
    listing=out/(source.stem+'.lst')
    code=listing.read_text(encoding='cp1251')
    main=code.split('_main:',1)[1].split('L_end_main:',1)[0]
    assert re.search(r'\bUBFX\s+R1, R0, #31, #1',main)
    assert re.search(r'\bBFC\s+R0, #31, #1',main)
    return {'values':values, 'binSha256':built['sha256'], 'listingSha256':sha(listing)}


def watch_storage(address,log):
    def factory(architecture,mode):
        cpu=Uc(architecture,mode)
        original=cpu.ctl_set_cpu_model

        def watch(uc,access,current,width,value,_):
            if log or access!=UC_MEM_READ and width==4 and value==START:
                log.append(('read' if access==UC_MEM_READ else 'write',current,width,value))

        def select(model):
            original(model)
            cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,watch,begin=address,end=address+3)

        cpu.ctl_set_cpu_model=select
        return cpu
    return factory


def run_probe(source,units,profile,values):
    out=WORK/source.stem/profile
    built=apc.build(source,units,out,profile,target=TARGET.name)
    symbols_file=out/(source.stem+'.symbols.txt')
    symbols={fields[2]:int(fields[0],16) for line in symbols_file.read_text().splitlines()
             if len(fields:=line.split())==3}
    owner='FLAGSTORE' if units else 'ORDINARYRAMBIT'
    address,=(value for name,value in symbols.items() if name.endswith('_$$_ALLBITS') and owner in name)
    log=[]
    with patch.object(emulator,'Uc',watch_storage(address,log)):
        result,_=emulator.execute_target(out,source.stem,len(values),MARKER,TARGET)
    assert result==values
    assert {item[1:3] for item in log}=={(address,4)},log
    assert [value for kind,_,_,value in log if kind=='write']==WRITES,log
    image=out/(source.stem+'.bin')
    assert built['sha256']==sha(image)
    return {'profile':profile,'values':result,'storageAddress':address,'binSha256':built['sha256'],
            'disasmSha256':sha(out/(source.stem+'.disasm.txt')),'trace':log}


def project_attempt(name, basename):
    root=ROOT/'legacy-snapshots/autonomy-20261206'/name
    project=root/(basename+'.mppar')
    include=json.loads((ROOT/'reports/include-dependencies.json').read_bytes())['bindings']
    directories=[root,*(ROOT/value for value in include[name+'/'+basename+'.mppar'])]
    for directory in directories:
        verify_snapshot(directory)
    expected=sha(project)
    try:
        built=apc.build(project,[],WORK/'projects'/name,'release',include_dirs=directories[1:],
                        fixes=['ether-address-copies'])
    except CompatibilityError as error:
        assert not ('uPerf.mpas' in str(error) and error.code=='MP022' and
                    (error.line==20 if name=='Aero15t' else error.line==21)),error
        attempt={'status':'stopped','diagnostic':str(error).replace(str(root),'$SNAPSHOT')}
    else:
        attempt={'status':built['status']}
    for directory in directories:
        verify_snapshot(directory)
    assert sha(project)==expected
    return dict(attempt,projectSha256=expected,snapshotsVerified=True)


def main():
    source=write(WORK/'inputs','OrdinaryRAMBit',DIRECT)
    unit=write(WORK/'inputs','FlagStore',UNIT)
    imported=write(WORK/'inputs','ImportedRAMBit',IMPORTED)
    oracle=native_probe(source)
    report={'status':'passed','hardwareTested':False,'target':TARGET.name,'native':oracle,
            'sourceSha256':{path.name:sha(path) for path in (source,unit,imported)},
            'profiles':{},'projects':{}}
    for path,units,values in ((source,[],oracle['values']), (imported,[unit],[1,17,1,23])):
        report['profiles'][path.stem]=[run_probe(path,units,profile,values) for profile in ('debug','release')]
        print(path.stem,values,flush=True)
    for project,basename in [('Aero15t','Aero15t'),('GOZ-Shuttle','G3D')]:
        report['projects'][project]=project_attempt(project,basename)
        print(project,report['projects'][project],flush=True)
    (ROOT/'reports/f767-ordinary-ram-sbit-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
