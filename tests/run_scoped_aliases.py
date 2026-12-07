"""Dev1585 aliases/record layout and floating-point value/VAR calls on six CPUs."""
import json,re,struct
import compare_targets as native
from compat.targets import TARGETS
from compat.frontend import CompatibilityError
from run_record_layout import observe
from run_record_strings import native_values
from emulator_version import engine_info
import apc

ROOT=native.ROOT;WORK=ROOT/'build/scoped-alias-tests';MARKER=0x600D0068
LEGACY=ROOT/'legacy-snapshots/autonomy-20261206/GozStend/Dev1585.mpas'
LEGACY_SHA='2054b5bf4c05695bb17280bca721226f16cbc47ce39bdfb3df2864cad4e4e1e6'


def prepare():
    assert native.sizes.sha(LEGACY)==LEGACY_SHA
    text=LEGACY.read_text(encoding='cp1251')
    block=re.search(r'Single = Real;.*?tRecBuf = record.*?\bend;',text,re.S).group(0)
    # Keep declaration tokens verbatim; remove only comments/blank lines for ASCII fixtures.
    declarations='type\n'+'\n'.join(line.split('//')[0].rstrip() for line in block.splitlines() if line.split('//')[0].strip())+'\n'
    fields=[];offset=0
    record=declarations.split('record',1)[1].rsplit('end;',1)[0]
    for names,kind in re.findall(r'([\w,]+)\s*:\s*(\w+)\s*;',record):
        width={'byte':1,'Single':4,'SmallInt':2}[kind]
        for name in names.split(','):
            offset=(offset+width-1)//width*width;fields.append((name,kind,offset,width));offset+=width
    size=(offset+3)//4*4
    assert len(fields)==35 and size==72,(len(fields),size)
    expected=[4,2,size];body=['Results[0]:=SizeOf(Single);Results[1]:=SizeOf(SmallInt);Results[2]:=SizeOf(Packet);OutputIndex:=3;']
    raw=bytearray(size)
    body+=['Bytes:=@Packet;I:=0;while I<SizeOf(Packet)do begin Bytes^:=0;Inc(Bytes);Inc(I);end;']
    for n,(name,kind,position,width) in enumerate(fields):
        # Existing .bN guard rejects ordinary fields too; retain their exact
        # declarations/padding but leave bytes zero, and record this limitation.
        if re.fullmatch(r'b\d+',name):continue
        value=n+0.5 if kind=='Single' else -100-n if kind=='SmallInt' else n+1
        fmt={'Single':'f','SmallInt':'h','byte':'B'}[kind]
        raw[position:position+width]=struct.pack('<'+fmt,value)
        body+=['Packet.'+name+':='+str(value)+';',
            'Results[OutputIndex]:=dword(@Packet.'+name+')-dword(@Packet);Inc(OutputIndex);',
            'Results[OutputIndex]:=SizeOf(Packet.'+name+');Inc(OutputIndex);']
        expected += [position,width]
    body+=['Bytes:=@Packet;I:=0;while I<SizeOf(Packet)do begin Results[OutputIndex]:=Bytes^;Inc(OutputIndex);Inc(Bytes);Inc(I);end;']
    expected+=list(raw)
    samples=[(0,-3),(1.5,2),(-2.25,7),(32768,-32768),(-65536,32767),(0.125,-1)]
    for value,integer in samples:
        body+=['X:='+str(value)+';Y:='+str(integer)+';X:=Mix(X,Y);Bits:=@X;Results[OutputIndex]:=Bits^;Inc(OutputIndex);',
            'Bump(X,Y);Results[OutputIndex]:=Bits^;Inc(OutputIndex);',
            'Results[OutputIndex]:=word(Y);Inc(OutputIndex);']
        expected += [struct.unpack('<I',struct.pack('<f',value*2+integer))[0],
            struct.unpack('<I',struct.pack('<f',(value*2+integer)*2+integer))[0],(integer-1)&65535]
    body+=['Results[OutputIndex]:=$600D0068;']
    signature='function Mix(A:Single;B:SmallInt):Single;\nprocedure Bump(var A:Single;var B:SmallInt);\n'
    functions='function Mix(A:Single;B:SmallInt):Single;var Tmp:Single;begin Tmp:=A*2+B;result:=Tmp;end;\nprocedure Bump(var A:Single;var B:SmallInt);begin A:=Mix(A,B);B:=B-1;end;\n'
    variables='var Results:array[0..'+str(len(expected))+']of dword;Packet:tRecBuf;X:Single;Y:SmallInt;Bits:^dword;Bytes:^byte;I,OutputIndex:word;\n'
    action='\n'.join(body)
    private='unit PrivateAliases;procedure Run;function ReadItem(idx:word):dword;implementation\n'+declarations+variables+functions+'procedure Run;begin '+action+'end;function ReadItem(idx:word):dword;begin result:=Results[idx];end;end.'
    sources={
        'AliasProbe':'program AliasProbe;\n'+declarations+variables+functions+'begin '+action+'while true do;end.',
        'AliasTypes':'unit AliasTypes;\n'+declarations+signature+'implementation\n'+functions+'end.',
        'ImportedAliasProbe':'program ImportedAliasProbe;uses AliasTypes;\n'+variables+'begin '+action+'while true do;end.',
        'PrivateAliases':private.replace('Results','Stored'),
        'PrivateAliasProbe':'program PrivateAliasProbe;uses PrivateAliases;var Results:array[0..'+str(len(expected))+']of dword;I:word;begin Run();I:=0;while I<'+str(len(expected))+'do begin Results[I]:=ReadItem(I);Inc(I);end;Results[I]:=$600D0068;while true do;end.'}
    paths={}
    for name,source in sources.items():
        p=WORK/'inputs'/(name+'.mpas');p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes((source+'\n').replace('\n','\r\n').encode('ascii'));paths[name]=p
    return paths,expected,fields


def main():
    paths,expected,fields=prepare()
    tracked=['tests/run_scoped_aliases.py','compat/scoped_aliases.py','compat/frontend.py','compat/callback_project.py','compat/runtime/MikroTypes.pas','tests/run_record_layout.py','tests/run_record_strings.py']
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),'legacySha256':LEGACY_SHA,
        'limitation':'Exact record declarations retained; b0..b17 remain zero because ordinary .bN field access is still rejected as MP003. Other field offsets/sizes and all 72 raw bytes are checked.',
        'expected':expected,'fields':fields,'targets':{},'inputHashes':{p.name:native.sizes.sha(p) for p in paths.values()},
        'sourceHashes':{p:native.sizes.sha(ROOT/p) for p in tracked}}
    try:
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target);report['targets'][target.name]={}
            for form,name,units in [('program','AliasProbe',[]),('imported','ImportedAliasProbe',['AliasTypes']),('private','PrivateAliasProbe',['PrivateAliases'])]:
                entry=paths[name];unit_paths=[paths[u] for u in units];row=report['targets'][target.name][form]={}
                out,built=native.build_native(compiler,target,entry,unit_paths)
                values,stats=native_values(out,built,target,compiler,name,len(expected),MARKER,include_stats=True)
                assert values==expected,(target.name,form,'native',[(i,a,b) for i,(a,b) in enumerate(zip(values,expected)) if a!=b][:5])
                row['native']={'binSha256':built['sha256'],'flashBytes':built['flashBinBytes'],'staticRamBytes':built['staticRamBytes'],'observations':len(values),'execution':stats,'inputs':built['inputHashes']}
                for profile in ('debug','release'):
                    out=WORK/target.name/form/profile;built=apc.build(entry,unit_paths,out,profile,target=target.name)
                    values,stats=observe(out,name,len(expected),MARKER,target)
                    assert values==expected,(target.name,form,profile,[(i,a,b) for i,(a,b) in enumerate(zip(values,expected)) if a!=b][:5])
                    row[profile]={'binSha256':built['sha256'],'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'observations':len(values),'execution':stats}
                print(target.name,form,len(expected),'alias/layout/arithmetic observations match',flush=True)
        bad=WORK/'BadAlias.mpas';bad.write_bytes(b'program BadAlias;\r\nvar X:Single;\r\nbegin end.\r\n')
        out=WORK/'STM32F401RC/program/release';assert (out/'build-result.json').exists()
        try:apc.build(bad,[],out,'release',target='STM32F401RC')
        except CompatibilityError as exc:
            assert exc.code=='MP007' and exc.line==2
            assert not (out/'build-result.json').exists()
            report['negative']={'case':'implicit builtin Single','code':exc.code,'line':exc.line,'staleMarkerRemoved':True}
        else:raise AssertionError('Undeclared Single accepted')
        assert native.sizes.sha(LEGACY)==LEGACY_SHA
        report['status']='passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/scoped-alias-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':main()
