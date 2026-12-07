"""Production scalar scope lowering, independent values and native controls."""
import json,re
import investigate_ram_scopes as investigation
import compare_targets as native
from compat.targets import TARGETS
from emulator_version import engine_info
import apc

ROOT=native.ROOT;WORK=ROOT/'build/ram-scope-tests'


def prepare(kind,storage):
    investigation.WORK=WORK/'research-inputs'
    paths,expected=investigation.prepare(kind,storage)
    text=paths[0].read_text(encoding='ascii')
    # Keep expressions inside the already verified assignment subset.
    text=text.replace('ResultIndex:word;','ResultIndex:word;Observed:dword;')
    text=re.sub(r'Save\((ScopedValue\.\d+)\);',r'Observed:=\1;Save(Observed);',text)
    folder=WORK/'inputs'/kind/storage;folder.mkdir(parents=True,exist_ok=True)
    sources={}
    def save(name,text):
        path=folder/name;path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(text.replace('\n','\r\n').encode('ascii'));return path
    sources['native']=save('native/NativeScopeProbe.mpas',text)
    sources['program']=save('program/ExplicitScopeProbe.mpas',text.replace('NativeScopeProbe','ExplicitScopeProbe',1))
    unit=text.replace('program NativeScopeProbe;','unit ScopeProbeUnit;procedure RunProbe;',1)
    unit=unit.replace('procedure Save(', 'implementation\nprocedure Save(',1)
    unit=unit.replace('begin ResultIndex:=0;', 'procedure RunProbe;\nbegin ResultIndex:=0;',1)
    assert unit.rstrip().endswith('end.')
    unit=unit.rstrip()[:-4]+'end;\nend.\n'
    sources['unit']=save('unit/ScopeProbeUnit.mpas',unit)
    sources['unit-main']=save('unit/ExplicitScopeProbe.mpas',
        'program ExplicitScopeProbe;uses ScopeProbeUnit;begin RunProbe;end.\n')
    return sources,expected


def recursive_source():
    text='''program ExplicitScopeProbe;
var Results:array[0..16]of dword;ResultIndex:word;ScopedValue:byte;
procedure Recurse(Depth:word);
var ScopedValue:word;Canary:byte;
begin
  ScopedValue:=Depth;ScopedValue.15:=1;Canary:=Depth+10;
  if Depth>0 then Recurse(Depth-1);
  Results[ResultIndex]:=ScopedValue;Inc(ResultIndex);
  Results[ResultIndex]:=ScopedValue.15;Inc(ResultIndex);
  Results[ResultIndex]:=Canary;Inc(ResultIndex);
end;
begin
  ResultIndex:=0;ScopedValue:=$5A;ScopedValue.7:=1;
  Recurse(4);Results[15]:=ScopedValue;Results[16]:=$600D0084;
  while true do;
end.
'''
    p=WORK/'inputs/recursive/ExplicitScopeProbe.mpas';p.parent.mkdir(parents=True,exist_ok=True)
    p.write_bytes(text.replace('\n','\r\n').encode('ascii'))
    return p,[v for d in range(5) for v in (0x8000+d,1,d+10)]+[0xda]


def main():
    tracked=['tests/run_ram_scopes.py','tests/investigate_ram_scopes.py','tests/compare_targets.py',
        'compat/ram_scopes.py','compat/sbits.py','compat/ram_bits.py','compat/armbuild.py',
        'compat/frontend.py','compat/sbit_bindings.py','compat/callback_project.py',
        'compat/records.py','compat/scoped_aliases.py','compat/strings.py',
        'tests/test_ram_scopes.py','tests/test_ram_bits.py','apc.py']
    report={'status':'running','hardwareTested':False,'productionLowering':True,
        'emulator':engine_info(),'sourceHashes':{p:native.sizes.sha(ROOT/p) for p in tracked},
        'fpcSha256':native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
        'scope':'Five scalar storage types, local/value/VAR; actual frontend, program/unit, shadowed globals and sibling routine parameters; canaries, low/high/sign bits. Recursive controls are FPC-only. Native known errors remain explicit outcomes.',
        'targets':{}}
    output=ROOT/'reports/ram-scope-tests.json'
    try:
        for target in TARGETS.values():
            native.WORK=WORK/'native';compiler=native.prepare_native(target)
            rows=report['targets'][target.name]={'cases':{},'recursive':{}}
            for kind in investigation.KINDS:
                for storage in ('local','value','var'):
                    sources,expected=prepare(kind,storage)
                    row=rows['cases'][kind+'-'+storage]={'expected':expected,
                        'inputHashes':{k:native.sizes.sha(p) for k,p in sources.items()},'builds':{}}
                    jobs=[('native',(),False),('native-O5-SSA',('-O11111115','-SSA'),False),
                        ('debug',None,False),('release',None,False),
                        ('unit-debug',None,True),('unit-release',None,True)]
                    for label,options,unit in jobs:
                        fpc=options is None
                        if fpc:
                            out=WORK/target.name/kind/storage/label
                            built=apc.build(sources['unit-main'] if unit else sources['program'],
                                [sources['unit']] if unit else [],out,label.removeprefix('unit-'),target=target.name)
                        else:
                            native.WORK=WORK/'native'/kind/storage/label
                            try:out,built=native.build_native(compiler,target,sources['native'],[],options=options)
                            except RuntimeError as exc:
                                assert target.name=='STM32G030F6' and storage=='var' and 'bad argument allignment' in str(exc),str(exc)
                                row['builds'][label]={'status':'known-native-link-failure','diagnostic':str(exc)}
                                continue
                        values,stats=investigation.observe(out,built,target,compiler,fpc,len(expected))
                        assert values==expected,(target.name,kind,storage,label,[(i,a,b) for i,(a,b) in enumerate(zip(values,expected)) if a!=b][:6])
                        status='matched'
                        if target.cpu=='cortex-m0plus' and stats['unalignedAccesses']:
                            assert not fpc and kind=='byte' and storage=='var'
                            status='invalid-native-M0-alignment'
                        if fpc:assert stats['unalignedAccesses']==0
                        row['builds'][label]={'status':status,'values':values,'execution':stats,
                            'binSha256':built['sha256'],'flashBytes':built['flashBytes' if fpc else 'flashBinBytes'],
                            'staticRamBytes':built['staticRamBytes']}
                        if not fpc:row['builds'][label]['compilerInputs']=built['inputHashes']
                    output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
                print(target.name,kind,'production program/unit scope cases passed',flush=True)
            source,expected=recursive_source()
            for profile in ('debug','release'):
                out=WORK/target.name/'recursive'/profile
                built=apc.build(source,[],out,profile,target=target.name)
                values,stats=investigation.observe(out,built,target,compiler,True,len(expected))
                assert values==expected and stats['unalignedAccesses']==0
                rows['recursive'][profile]={'values':values,'execution':stats,
                    'sourceSha256':native.sizes.sha(source),'binSha256':built['sha256'],
                    'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes']}
            print(target.name,'five recursive frames retain locals and shadowed global',flush=True)
        report['status']='passed production controls; native defects recorded'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':main()
