"""Pinned Dev1585 packet constants and exhaustive byte-code initializers."""
import json,re
from pathlib import Path
import compare_targets as native
from run_record_layout import observe
from run_record_strings import native_values
from compat.targets import TARGETS
from emulator_version import engine_info
import apc

ROOT=native.ROOT;WORK=ROOT/'build/byte-constant-tests';MARKER=0x600D0066
LEGACY=ROOT/'legacy-snapshots/autonomy-20261206/GozStend/Dev1585.mpas'
LEGACY_SHA='2054b5bf4c05695bb17280bca721226f16cbc47ce39bdfb3df2864cad4e4e1e6'


def prepare():
    assert native.sizes.sha(LEGACY)==LEGACY_SHA
    declarations=re.findall(r'cFUN\w*\s*:\s*array\[\d+\.\.\d+\]\s*of\s*byte\s*=\s*\(.*?\);',LEGACY.read_text(encoding='cp1251'),re.S|re.I)
    assert len(declarations)==17,len(declarations)
    declarations+=['ByteCodes:array[0..255]of byte=('+','.join('#'+str(n) for n in range(256))+');']
    ascii_values=[n for n in range(32,127) if n!=39]
    declarations+=['Printable:array[7..100]of byte=('+','.join("'"+chr(n)+"'" for n in ascii_values)+');']
    expected=[];spec=[];run=['OutputIndex:=0;']
    for declaration in declarations:
        name,lo,hi,payload=re.fullmatch(r'(\w+)\s*:\s*array\[(\d+)\.\.(\d+)\]\s*of\s*byte\s*=\s*\((.*?)\);',declaration,re.S|re.I).groups()
        # Independent tokenizer for pinned literal-only inputs (commas may be quoted).
        items=re.findall(r"'[^']'|#\d+|0x[0-9a-fA-F]+|\d+",payload)
        data=bytes(ord(s[1]) if s.startswith("'") else int(s[1:]) if s.startswith('#') else int(s,0) for s in items)
        lo=int(lo);hi=int(hi);assert len(data)==hi-lo+1,(name,len(data),lo,hi)
        expected += [len(data),*data,data[0],data[-1]]
        spec.append({'name':name,'lower':lo,'upper':hi,'bytes':data.hex()})
        run += ['Results[OutputIndex]:=SizeOf('+name+');Inc(OutputIndex);',
            'Ptr:=@'+name+';I:=0;',
            'while I<'+str(len(data))+' do begin Results[OutputIndex]:=Ptr^;Inc(Ptr);Inc(I);Inc(OutputIndex);end;',
            'Results[OutputIndex]:='+name+'['+str(lo)+'];Inc(OutputIndex);',
            'Results[OutputIndex]:='+name+'['+str(hi)+'];Inc(OutputIndex);']
    run += ['Results[OutputIndex]:=dword(@'+s['name']+');Inc(OutputIndex);' for s in spec]
    count=len(expected)+len(spec)
    variables='var Results:array[0..'+str(count)+']of dword;Ptr:^byte;I,OutputIndex:word;\n'
    body='\n'.join(run)+'\nResults['+str(count)+']:=$600D0066;\n'
    prefix='const\n'+'\n'.join(declarations)+'\n'+variables
    sources={'ByteConstProbe':'program ByteConstProbe;\n'+prefix+'begin\n'+body+'while true do;end.\n',
        'ByteConstWorker':'unit ByteConstWorker;\nprocedure Run;\nfunction ReadItem(idx:word):dword;\nimplementation\n'+(prefix+'procedure Run;begin\n'+body+'end;\nfunction ReadItem(idx:word):dword;begin result:=Results[idx];end;\nend.\n').replace('Results','Stored'),
        'ByteConstUnitProbe':'program ByteConstUnitProbe;\nuses ByteConstWorker;\nvar Results:array[0..'+str(count)+']of dword;I:word;\nbegin Run();I:=0;while I<'+str(count)+' do begin Results[I]:=ReadItem(I);Inc(I);end;Results['+str(count)+']:=$600D0066;while true do;end.\n'}
    paths={}
    for name,text in sources.items():
        p=WORK/'inputs'/(name+'.mpas');p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(text.replace('\n','\r\n').encode('ascii'));paths[name]=p
    return paths,spec,expected,count


def validate(out,name,values,spec,expected,base,size):
    assert values[:len(expected)]==expected
    image=(out/(name+'.bin')).read_bytes()
    addresses=values[len(expected):];assert len(addresses)==len(spec)
    for address,item in zip(addresses,spec):
        raw=bytes.fromhex(item['bytes'])
        assert base<=address and address+len(raw)<=base+size,(item,address)
        assert image[address-base:address-base+len(raw)]==raw,item
    return {'observations':len(expected),'flashAddresses':addresses}


def main(native_only=False):
    paths,spec,expected,count=prepare()
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
        'legacySha256':LEGACY_SHA,'specification':spec,'expected':expected,'targets':{},
        'inputHashes':{p.name:native.sizes.sha(p) for p in paths.values()}}
    tracked=['tests/run_byte_constants.py','compat/byte_constants.py','compat/frontend.py','compat/arrays.py','compat/ascii.py','compat/capacities.py','compat/callback_project.py','tests/run_record_layout.py','tests/run_record_strings.py']
    report['sourceHashes']={p:native.sizes.sha(ROOT/p) for p in tracked if (ROOT/p).exists()}
    try:
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target);report['targets'][target.name]={}
            for form,entry,units in [('program',paths['ByteConstProbe'],[]),('unit',paths['ByteConstUnitProbe'],[paths['ByteConstWorker']])]:
                row=report['targets'][target.name][form]={}
                out,built=native.build_native(compiler,target,entry,units)
                values=native_values(out,built,target,compiler,entry.stem,count,MARKER)
                machine=native.machine(target,compiler)
                checked=validate(out,entry.stem,values,spec,expected,machine['flashBase'],machine['regions'][0][1])
                row['native']={**checked,'binSha256':built['sha256'],'flashBytes':built['flashBinBytes'],'staticRamBytes':built['staticRamBytes'],'inputs':built['inputHashes']}
                if not native_only:
                    for profile in ('debug','release'):
                        out=WORK/target.name/form/profile;built=apc.build(entry,units,out,profile,target=target.name)
                        values,stats=observe(out,entry.stem,count,MARKER,target)
                        checked=validate(out,entry.stem,values,spec,expected,target.flash_base,target.flash_bytes)
                        row[profile]={**checked,'binSha256':built['sha256'],'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'execution':stats}
                print(target.name,form,len(expected),'byte constant observations and',len(spec),'Flash checks pass',flush=True)
        if not native_only:
            from compat.frontend import CompatibilityError
            bad=WORK/'BadByteConst.mpas';out=WORK/'STM32F401RC/program/release'
            bad.write_bytes(b"program BadByteConst;\r\nconst B:array[0..0]of byte=('AB');\r\nbegin end.\r\n")
            assert (out/'build-result.json').exists()
            try:apc.build(bad,[],out,'release',target='STM32F401RC')
            except CompatibilityError as exc:
                assert exc.code=='MP001' and exc.line==2,(exc.code,exc.line)
                assert not (out/'build-result.json').exists()
                report['negative']=[{'case':'multicharacter initializer','code':exc.code,'line':exc.line,'staleMarkerRemoved':True}]
            else:raise AssertionError('Multicharacter Byte initializer accepted')
            bad.write_bytes(b"program BadByteConst;\r\nconst B:array[0..0]of byte=('A');\r\nbegin\r\nB[0]:=0;\r\nend.\r\n")
            try:apc.build(bad,[],WORK/'readonly-negative','release',target='STM32F401RC')
            except RuntimeError as exc:
                assert 'const' in str(exc).lower(),str(exc)
                report['negative'].append({'case':'constant write','diagnostic':str(exc)})
            else:raise AssertionError('Byte constant write accepted')
        assert native.sizes.sha(LEGACY)==LEGACY_SHA
        report['status']='native-passed' if native_only else 'passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/byte-constant-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    import sys
    main('--native-only' in sys.argv)
