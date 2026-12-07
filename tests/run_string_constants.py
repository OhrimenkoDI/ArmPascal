"""Read-only zero-terminated constants, including six unchanged Dev1585 declarations."""
import json
import re
from pathlib import Path
import compare_targets as native
from run_record_layout import observe
from run_record_strings import native_values
from compat.targets import TARGETS
from emulator_version import engine_info
import apc

ROOT=native.ROOT
WORK=ROOT/'build/string-constant-tests'
MARKER=0x600D0063
LEGACY=ROOT/'legacy-snapshots/autonomy-20261206/GozStend/Dev1585.mpas'
LEGACY_SHA='2054b5bf4c05695bb17280bca721226f16cbc47ce39bdfb3df2864cad4e4e1e6'


def prepare():
    assert native.sizes.sha(LEGACY)==LEGACY_SHA,'Immutable Dev1585 snapshot changed'
    text=LEGACY.read_text(encoding='cp1251')
    declarations=["PadText:string[6]='AB';","FullText:string[4]='WXYZ';",
        "EmptyText:string[3]='';","CodesText:string[5]='A'+#$0D+#10;",
        "SingleText:string[1]=#$41;","LongText:string[300]='"+'Z'*255+"';"]
    legacy=[m[0] for m in re.finditer(r'cInit\d\s*:\s*string\[\d+\]\s*=.*?;',text)]
    assert len(legacy)==6
    declarations+=legacy
    expected=[];spec=[]
    for declaration in declarations:
        name,capacity=re.match(r'(\w+)\s*:\s*string\[(\d+)\]',declaration).groups()
        capacity=int(capacity)
        # Independent oracle: these pinned inputs contain only unescaped ASCII
        # literals and numeric character codes. Do not call adapter parser here.
        payload=bytearray()
        for literal,number in re.findall(r"'([^']*)'|#(\$[0-9A-Fa-f]+|[0-9]+)",declaration):
            if number:payload.append(int(number[1:],16) if number.startswith('$') else int(number))
            else:payload.extend(literal.encode('ascii'))
        raw=bytes(payload)+bytes(capacity+1-len(payload))
        expected += [len(payload),capacity+1,*raw,sum(payload)]
        spec.append({'name':name,'capacity':capacity,'bytes':raw.hex()})
    # Copy, concatenation and an indexed read, each with a separate native check.
    expected += [2,65,66,0,3,65,66,90,0,66]
    count=len(expected)+len(spec) # trailing addresses verified by range/raw data
    lines=['program StringConstProbe;','const',*declarations,
        'var Results:array[0..'+str(count)+']of dword;Ptr:^byte;OutputIndex,K:word;',
        '    DestText:string[10];',
        'function SumBytes(P:^byte;N:word):dword;',
        'var Total:dword;J:word;',
        'begin Total:=0;J:=0;while J<N do begin Total:=Total+P^;Inc(P);Inc(J);end;result:=Total;end;',
        'begin OutputIndex:=0;']
    for item in spec:
        name=item['name'];cap=item['capacity']
        lines += ['Results[OutputIndex]:=Length('+name+');Inc(OutputIndex);',
            'Results[OutputIndex]:=SizeOf('+name+');Inc(OutputIndex);','Ptr:=@'+name+';K:=0;',
            'while K<'+str(cap+1)+' do begin Results[OutputIndex]:=Ptr^;Inc(Ptr);Inc(OutputIndex);Inc(K);end;',
            'Results[OutputIndex]:=SumBytes(@'+name+',Length('+name+'));Inc(OutputIndex);']
    lines += ['DestText:=PadText;Results[OutputIndex]:=Length(DestText);Inc(OutputIndex);',
        'K:=0;while K<3 do begin Results[OutputIndex]:=DestText[K];Inc(OutputIndex);Inc(K);end;',
        "DestText:=PadText+'Z';Results[OutputIndex]:=Length(DestText);Inc(OutputIndex);",
        'K:=0;while K<4 do begin Results[OutputIndex]:=DestText[K];Inc(OutputIndex);Inc(K);end;',
        'Results[OutputIndex]:=PadText[1];Inc(OutputIndex);']
    lines += ['Results[OutputIndex]:=dword(@'+s['name']+');Inc(OutputIndex);' for s in spec]
    lines += ['Results['+str(count)+']:=$600D0063;while true do;end.']
    source=WORK/'inputs/StringConstProbe.mpas';source.parent.mkdir(parents=True,exist_ok=True)
    body='\n'.join(lines)+'\n'
    source.write_bytes(body.replace('\n','\r\n').encode('ascii'))
    declarations,run=body.split('\nbegin OutputIndex:=0;',1)
    private='unit uStringConstants;\nprocedure RunProbe;\nfunction ReadProbe(Index:word):dword;\nimplementation\n'
    private+=declarations.split('\n',1)[1]+'\nprocedure RunProbe;\nbegin OutputIndex:=0;'+run
    private=private.replace('while true do;end.','end;\nfunction ReadProbe(Index:word):dword;\nbegin result:=PrivateResults[Index];end;\nend.')
    private=re.sub(r'\bResults\b','PrivateResults',private)
    unit=source.parent/'uStringConstants.mpas';unit.write_bytes(private.replace('\n','\r\n').encode('ascii'))
    main=source.parent/'StringConstUnitProbe.mpas'
    wrapper=('program StringConstUnitProbe;\nuses uStringConstants;\nvar Results:array[0..'+str(count)+']of dword;I:word;\n'
        'begin RunProbe();I:=0;while I<'+str(count)+' do begin Results[I]:=ReadProbe(I);Inc(I);end;\n'
        'Results['+str(count)+']:=$600D0063;while true do;end.\n')
    main.write_bytes(wrapper.replace('\n','\r\n').encode('ascii'))
    return source,main,unit,spec,expected,count


def validate(out,name,values,spec,expected,flash_base,flash_bytes):
    assert values[:len(expected)]==expected,[(i,a,b) for i,(a,b) in enumerate(zip(values,expected)) if a!=b][:12]
    image=(out/(name+'.bin')).read_bytes();addresses=values[len(expected):]
    assert len(addresses)==len(spec)
    for item,addr in zip(spec,addresses):
        raw=bytes.fromhex(item['bytes'])
        assert flash_base<=addr and addr+len(raw)<=flash_base+flash_bytes,(item['name'],hex(addr),'outside Flash')
        offset=addr-flash_base
        assert image[offset:offset+len(raw)]==raw,(item['name'],'constant not in read-only image')
    return {'values':values[:len(expected)],'flashAddresses':dict(zip([s['name'] for s in spec],addresses))}


def main():
    source,unit_main,unit,spec,expected,count=prepare()
    tracked=[Path(__file__),ROOT/'compat/strings.py',ROOT/'compat/literals.py',ROOT/'tests/run_record_layout.py',ROOT/'tests/run_record_strings.py']
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
        'legacyPath':str(LEGACY.relative_to(ROOT)),'legacySha256':LEGACY_SHA,
        'scope':'Six unchanged Dev1585 declarations plus own empty/full/padded/255-byte/ASCII-code cases. Module constants in program and private unit. Length, SizeOf, indexing, bytes, pointer reads, copy, concat, actual Flash placement; not full Dev1585 or DMA hardware.',
        'sourceHashes':{str(p.relative_to(ROOT)):native.sizes.sha(p) for p in tracked},
        'inputHashes':{p.name:native.sizes.sha(p) for p in [source,unit_main,unit]},
        'fpcSha256':native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
        'specification':spec,'expected':expected,'targets':{}}
    try:
        for target in TARGETS.values():
            native.WORK=WORK/'native';compiler=native.prepare_native(target)
            report['targets'][target.name]={}
            for form,entry,units in [('program',source,[]),('unit',unit_main,[unit])]:
                row=report['targets'][target.name][form]={'profiles':{}}
                native.WORK=WORK/'native'/form
                out,built=native.build_native(compiler,target,entry,units,libraries=['__Lib_String.emcl'])
                values,stats=native_values(out,built,target,compiler,entry.stem,count,MARKER,include_stats=True)
                machine=native.machine(target,compiler)
                checked=validate(out,entry.stem,values,spec,expected,machine['flashBase'],machine['regions'][0][1])
                row['native']={**checked,'execution':stats,'flashBytes':built['flashBinBytes'],
                    'staticRamBytes':built['staticRamBytes'],'binSha256':built['sha256'],'inputs':built['inputHashes']}
                for profile in ['debug','release']:
                    out=WORK/target.name/form/profile
                    built=apc.build(entry,units,out,profile,target=target.name)
                    values,stats=observe(out,entry.stem,count,MARKER,target)
                    checked=validate(out,entry.stem,values,spec,expected,target.flash_base,target.flash_bytes)
                    row['profiles'][profile]={**checked,'execution':stats,'flashBytes':built['flashBytes'],
                        'staticRamBytes':built['staticRamBytes'],'binSha256':built['sha256']}
                print(target.name,form,len(expected),'matches plus',len(spec),'Flash constants',flush=True)
        assert native.sizes.sha(LEGACY)==LEGACY_SHA
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/string-constant-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':main()
