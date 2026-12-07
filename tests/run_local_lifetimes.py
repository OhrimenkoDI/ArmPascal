"""Long local lifetimes inspired by uTrack; NOT a reproduction of historical loss.

Generate own probes in build/. Immutable legacy files are only inventoried.
Exact IEEE binary32 values are compared to an independent host simulation.
"""
import json
import re
import struct
from pathlib import Path
import compare_targets as native
from compat.frontend import tokenize
from compat.targets import TARGETS
from emulator_version import engine_info
from run_record_layout import observe
from run_record_strings import native_values
import apc

ROOT=native.ROOT
WORK=ROOT/'build/local-lifetimes'
MARKER=0x600D0061
REAL_NAMES=('dist x4 y4 fi4 a1 a2 ang tt4 sqrx12 sqry12 sumsqrxy dx12 dy12 '
    'Dist_P0_P1 Dist_Pt_P0 Cos10 Sin10 vPrognoz Vsr P3_X P3_Y P2_X P2_Y pot '
    'LastK LastKo kSzam kspeed speedVrmp speedVzad Vlim Vmax kn lRulen lspeedVr lspeedVl').split()
SEEDS=[2,7,30,2]
STAGES=40


def bits(number):return struct.unpack('<I',struct.pack('<f',number))[0]


def expected(seed):
    values=[seed+(k+1)/2 for k in range(len(REAL_NAMES))]
    slots=[seed+3*k for k in range(64)]
    checksum=0;coordinate=seed+0.75;tag=seed+10
    for step in range(STAGES):
        a,b,c,d=[(step*5+offset)%len(values) for offset in range(4)]
        values[a]+=0.25 if (seed+step)%3==0 else 0.5
        values[b]+=1.5
        values[c]+=0.25
        values[d]+=1 if seed%2 else 2
        checksum+=19*(seed+step)+37
        if step%5==0:coordinate+=0.25;tag+=1
        slots[(step*7)%64]+=step
    return [*[bits(v) for v in values],STAGES-1,3,seed%2,seed+4,
            bits(coordinate),tag,checksum,*slots,1]


def prepare():
    # Same names at module and routine scope; every local is initialized.
    decl=['  '+','.join(REAL_NAMES)+':real;','  i,j:word;Stop:boolean;stylel:byte;',
          '  tmpPrimitive:TPrimitive;']
    expected_values=[0] # early exit emits only its Boolean return
    for seed in SEEDS:expected_values+=expected(seed)
    globals_expected=[*[bits(1000+k/2) for k in range(len(REAL_NAMES))],
                      60000,60001,1,77,bits(900.25),54321]
    expected_values+=globals_expected
    lines=['program LocalLifetimeProbe;',
        'type TPrimitive=record Coordinate:real;Tag:word;end;',
        '     TBitsPointer=^dword;',
        'var Results:array[0..'+str(len(expected_values))+']of dword;',
        '    ResultIndex:word;CallResult:boolean;',*decl,
        'procedure SaveWord(NumberValue:dword);',
        'begin Results[ResultIndex]:=NumberValue;Inc(ResultIndex);end;',
        'procedure SaveReal(NumberValue:real);var Ptr:TBitsPointer;',
        'begin Ptr:=TBitsPointer(@NumberValue);SaveWord(Ptr^);end;',
        'function ShadowLeaf(var Changed:real;Seed:word):word;',
        'var dist,x4,lspeedVr,lspeedVl:real;i,j:word;',
        '    LocalPad:array[0..15]of word;tmpPrimitive:TPrimitive;',
        'begin',
        '  dist:=Seed+0.5;x4:=Seed+0.25;lspeedVr:=Seed+1.5;lspeedVl:=Seed+2.5;',
        '  i:=0;while i<16 do begin LocalPad[i]:=Seed+i;Inc(i);end;',
        '  tmpPrimitive.Coordinate:=dist+x4;tmpPrimitive.Tag:=Seed+3;',
        '  Changed:=Changed+0.25;',
        '  j:=Seed*16+19;',
        '  if (dist+x4+lspeedVr+lspeedVl)<>(Seed*4+4.75) then j:=0;',
        '  if tmpPrimitive.Coordinate<>(Seed*2+0.75) then j:=0;',
        '  result:=LocalPad[0]+LocalPad[15]+j+tmpPrimitive.Tag;',
        'end;',
        'function TrackStress(Seed:word):boolean;',
        'var',*decl,'  LocalPad:array[0..63]of word;Checksum:dword;',
        'begin',
        '  result:=false;if Seed=0 then exit;',
        *['  '+name+':=Seed+'+str((k+1)/2)+';' for k,name in enumerate(REAL_NAMES)],
        '  Stop:=(Seed mod 2)=1;stylel:=Seed+4;',
        '  tmpPrimitive.Coordinate:=Seed+0.75;tmpPrimitive.Tag:=Seed+10;',
        '  i:=0;while i<64 do begin LocalPad[i]:=Seed+i*3;Inc(i);end;',
        '  Checksum:=0;']
    for step in range(STAGES):
        a,b,c,d=[REAL_NAMES[(step*5+offset)%len(REAL_NAMES)] for offset in range(4)]
        lines += ['  i:='+str(step)+';',
            '  if (Seed+i) mod 3=0 then '+a+':='+a+'+0.25',
            '  else '+a+':='+a+'+0.5;',
            '  j:=0;',
            '  while j<3 do begin',
            '    '+b+':='+b+'+0.5;',
            '    Inc(j);',
            '  end;',
            '  Checksum:=Checksum+ShadowLeaf('+c+',Seed+i);',
            '  if Stop then '+d+':='+d+'+1.0 else '+d+':='+d+'+2.0;',
            '  if i mod 5=0 then begin',
            '    tmpPrimitive.Coordinate:=tmpPrimitive.Coordinate+0.25;',
            '    Inc(tmpPrimitive.Tag);',
            '  end;',
            '  LocalPad['+str((step*7)%64)+']:=LocalPad['+str((step*7)%64)+']+i;']
    lines += ['  SaveReal('+name+');' for name in REAL_NAMES]
    lines += ['  SaveWord(i);SaveWord(j);',
        '  if Stop then SaveWord(1) else SaveWord(0);',
        '  SaveWord(stylel);SaveReal(tmpPrimitive.Coordinate);SaveWord(tmpPrimitive.Tag);',
        '  SaveWord(Checksum);',
        '  i:=0;while i<64 do begin SaveWord(LocalPad[i]);Inc(i);end;',
        '  result:=true;', 'end;', 'begin', '  ResultIndex:=0;',
        *['  '+name+':='+str(1000+k/2)+';' for k,name in enumerate(REAL_NAMES)],
        '  i:=60000;j:=60001;Stop:=true;stylel:=77;',
        '  tmpPrimitive.Coordinate:=900.25;tmpPrimitive.Tag:=54321;',
        '  CallResult:=TrackStress(0);if CallResult then SaveWord(1) else SaveWord(0);']
    for seed in SEEDS:
        lines+=['  CallResult:=TrackStress('+str(seed)+');',
                '  if CallResult then SaveWord(1) else SaveWord(0);']
    lines+=['  SaveReal('+name+');' for name in REAL_NAMES]
    lines+=['  SaveWord(i);SaveWord(j);if Stop then SaveWord(1) else SaveWord(0);',
        '  SaveWord(stylel);SaveReal(tmpPrimitive.Coordinate);SaveWord(tmpPrimitive.Tag);',
        '  Results['+str(len(expected_values))+']:=$600D0061;', '  while true do;', 'end.']
    source=WORK/'inputs/LocalLifetimeProbe.mpas';source.parent.mkdir(parents=True,exist_ok=True)
    source.write_bytes(('\r\n'.join(lines)+'\r\n').encode('ascii'))
    return source,expected_values


def inventory():
    rows=[]
    for project in ['GOZ-Shuttle','GOZ-G2T']:
        path=ROOT/'legacy-snapshots/autonomy-20261206'/project/'Navi/uTrack.mpas'
        text=path.read_text(encoding='cp1251');tokens=tokenize(text,str(path))
        routines=list(re.finditer(r'^[ \t]*(?:function|procedure)\s+(\w+)\b',text,re.I|re.M))
        start=next(m for m in reversed(routines) if m[1].lower()=='trackfind')
        end=next((m.start() for m in routines if m.start()>start.start()),len(text))
        names={n.lower() for n in REAL_NAMES+['i','j','stop','stylel','tmpPrimitive']}
        outside={}
        for token in tokens:
            if token.kind!='id' or token.text.lower() not in names or token.start<end:continue
            owner=next((m[1] for m in reversed(routines) if m.start()<=token.start),'?')
            outside.setdefault(owner,{}).setdefault(token.text.lower(),[]).append(token.line)
        rows.append({'path':str(path.relative_to(ROOT)),'sha256':native.sizes.sha(path),
            'trackFindStartLine':text.count('\n',0,start.start())+1,
            'nextRoutineLine':text.count('\n',0,end)+1,
            'laterLexicalOccurrences':outside,
            'note':'Lexical names only, not resolved bindings. In GOZ-Shuttle Rotate has local LastK/Vmax; in GOZ-G2T Rotate uses globals. nextRoutineLine is not the exact TrackFind end (intervening global declarations may exist). No automatic relocation; no source is modified.'})
    return rows


def prepare_unit(source,count):
    text=source.read_text(encoding='ascii')
    declarations,body=text.split('\nbegin\n  ResultIndex:=0;',1)
    declarations=declarations.split('\n',1)[1]
    unit_text=('unit uLocalLifetime;\nprocedure RunProbe;\n'
        'function ReadProbe(Index:word):dword;\nimplementation\n'+declarations+
        '\nprocedure RunProbe;\nbegin\n  ResultIndex:=0;'+body)
    unit_text=unit_text.replace('  while true do;\nend.','end;\n'
        'function ReadProbe(Index:word):dword;\nbegin result:=LocalResults[Index];end;\nend.')
    unit_text=re.sub(r'\bResults\b','LocalResults',unit_text)
    unit=source.parent/'uLocalLifetime.mpas'
    unit.write_bytes(unit_text.replace('\n','\r\n').encode('ascii'))
    main=source.parent/'LocalLifetimeUnitProbe.mpas'
    main_text=('program LocalLifetimeUnitProbe;\nuses uLocalLifetime;\n'
        'var Results:array[0..'+str(count)+']of dword;ProbeIndex:word;\nbegin\n'
        '  RunProbe();ProbeIndex:=0;\n'
        '  while ProbeIndex<'+str(count)+' do begin\n'
        '    Results[ProbeIndex]:=ReadProbe(ProbeIndex);Inc(ProbeIndex);\n  end;\n'
        '  Results['+str(count)+']:=$600D0061;\n  while true do;\nend.\n')
    main.write_bytes(main_text.replace('\n','\r\n').encode('ascii'))
    return main,unit


def main():
    source,expected_values=prepare()
    unit_main,unit=prepare_unit(source,len(expected_values))
    report={'status':'running','hardwareTested':False,'historicalBugReproduced':False,
        'scope':'Synthetic long numeric routine inspired by the user global workaround; not extracted TrackFind and no peripheral models. Exact binary32 retained locals, same-named globals/helper locals, repeated calls, early exit, VAR call and 64-word local array.',
        'emulator':engine_info(),'sourceSha256':native.sizes.sha(source),
        'unitSourceHashes':{p.name:native.sizes.sha(p) for p in (unit_main,unit)},
        'scriptSha256':native.sizes.sha(Path(__file__)),
        'fpcSha256':native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
        'legacyInventory':inventory(),'seeds':SEEDS,'stages':STAGES,
        'realLocals':REAL_NAMES,'expectedValues':expected_values,'targets':{}}
    try:
        for target in TARGETS.values():
            native.WORK=WORK/'native';compiler=native.prepare_native(target)
            row=report['targets'][target.name]={'native':{},'profiles':{}}
            # Lowest/highest documented optimization, both with/without SSA.
            for level,ssa in [(0,False),(5,False),(0,True),(5,True)]:
                key='O'+str(level)+('-SSA' if ssa else '')
                native.WORK=WORK/'native'/key
                options=['-O1111111'+str(level)]+(['-SSA'] if ssa else [])
                out,built=native.build_native(compiler,target,source,[],options=options)
                values,stats=native_values(out,built,target,compiler,source.stem,
                    len(expected_values),MARKER,include_stats=True)
                assert values==expected_values,(target.name,key,[(i,a,b) for i,(a,b) in enumerate(zip(values,expected_values)) if a!=b][:12])
                row['native'][key]={'values':values,'execution':stats,'options':options,
                    'flashBytes':built['flashBinBytes'],'staticRamBytes':built['staticRamBytes'],
                    'binSha256':built['sha256'],'inputs':built['inputHashes']}
                print(target.name,key,len(values),'local lifetime observations match',flush=True)
            for profile in ['debug','release']:
                out=WORK/target.name/profile
                built=apc.build(source,[],out,profile,target=target.name)
                values,stats=observe(out,source.stem,len(expected_values),MARKER,target)
                assert values==expected_values,(target.name,profile,[(i,a,b) for i,(a,b) in enumerate(zip(values,expected_values)) if a!=b][:12])
                row['profiles'][profile]={'values':values,'execution':stats,
                    'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],
                    'binSha256':built['sha256']}
                print(target.name,profile,len(values),'local lifetime observations match',flush=True)
            row['unit']={'native':{},'profiles':{}}
            for level,ssa in [(0,False),(5,False),(0,True),(5,True)]:
                key='O'+str(level)+('-SSA' if ssa else '')
                native.WORK=WORK/'native-unit'/key
                options=['-O1111111'+str(level)]+(['-SSA'] if ssa else [])
                out,built=native.build_native(compiler,target,unit_main,[unit],options=options)
                values,stats=native_values(out,built,target,compiler,unit_main.stem,
                    len(expected_values),MARKER,include_stats=True)
                assert values==expected_values,(target.name,'unit',key,[(i,a,b) for i,(a,b) in enumerate(zip(values,expected_values)) if a!=b][:12])
                row['unit']['native'][key]={'values':values,'execution':stats,'options':options,
                    'flashBytes':built['flashBinBytes'],'staticRamBytes':built['staticRamBytes'],
                    'binSha256':built['sha256'],'inputs':built['inputHashes']}
                print(target.name,'unit',key,len(values),'observations match',flush=True)
            for profile in ['debug','release']:
                out=WORK/target.name/('unit-'+profile)
                built=apc.build(unit_main,[unit],out,profile,target=target.name)
                values,stats=observe(out,unit_main.stem,len(expected_values),MARKER,target)
                assert values==expected_values,(target.name,'unit',profile,[(i,a,b) for i,(a,b) in enumerate(zip(values,expected_values)) if a!=b][:12])
                row['unit']['profiles'][profile]={'values':values,'execution':stats,
                    'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],
                    'binSha256':built['sha256']}
                print(target.name,'unit',profile,len(values),'observations match',flush=True)
        assert report['legacyInventory']==inventory(),'Snapshot changed during test'
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/local-lifetime-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':main()
