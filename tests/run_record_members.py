"""Actual Dev1585 packet builder and CRC, with a deterministic UART capture model."""
import hashlib,json,re,struct,functools,operator
import compare_targets as native
from compat.frontend import tokenize,CompatibilityError
from compat.targets import TARGETS
from run_record_layout import observe
from run_record_strings import native_values
from emulator_version import engine_info
import apc

ROOT=native.ROOT;WORK=ROOT/'build/record-member-tests';MARKER=0x600D0069
LEGACY=ROOT/'legacy-snapshots/autonomy-20261206/GozStend/Dev1585.mpas'
SHA='2054b5bf4c05695bb17280bca721226f16cbc47ce39bdfb3df2864cad4e4e1e6'
CASES=[([12.5,-1.25,4.0,-0.5,2.25],[0,25],[-32768,32767,16384,-1]),
       ([-32.0,0.0,0.125,65536.0,-2.5],[250,375],[100,-100,0,32767]),
       ([0.0,3.5,-0.25,1.0,0.5],[25,400],[-1,1,-16385,-32768])]


def clean(text):
    tokens=tokenize(text)
    result=''.join(('\n'*t.text.count('\n')+' ') if t.kind=='comment' else t.text for t in tokens)
    assert [t.text for t in tokens if t.kind not in ('comment','space')]==[t.text for t in tokenize(result) if t.kind not in ('comment','space')]
    result.encode('ascii')
    return result


def prepare():
    assert native.sizes.sha(LEGACY)==SHA
    text=LEGACY.read_text(encoding='cp1251');a=text.index('  tBuffer =');b=text.index('  end;',a)+len('  end;')
    declarations='type\n'+clean(text[a:b])+'\n'
    start=text.index('Procedure CalCRC(',text.index('implementation'));end=text.index('var\n  brwn0',start)
    raw=text[start:end];routines=clean(raw)
    fragment={'sha256Utf8':hashlib.sha256(raw.encode('utf-8')).hexdigest(),'firstLine':text[:start].count('\n')+1,
        'lastLine':text[:end].count('\n')+1,'executableTokensUnchanged':True}
    fields=[];offset=0
    for names,kind in re.findall(r'([\w,]+)\s*:\s*(\w+)\s*;',declarations.split('record',1)[1]):
        width={'byte':1,'Single':4,'SmallInt':2}[kind]
        for name in names.split(','):
            offset=(offset+width-1)//width*width;fields.append((name,kind,offset,width));offset+=width
    assert len(fields)==35
    expected=[];body=['OutputIndex:=0;'];packets=[]
    for floats,counters,acc in CASES:
        values=dict(zip(['Volts','Current','Thrust','TorqueLeft','TorqueRight'],floats))
        values.update(dict(zip(['h0','h1','h2','len','fun'],[0x24,0x52,0x3e,0x3a,3])))
        values.update({'G1':0.111607142,'RPM_Electr':counters[0]*2.0,'RPM_Opt':counters[1]*2.0})
        values.update({f'b{i}':3 if i<=10 or i==17 else 127 if i==12 else 0 for i in range(18)})
        values.update({name:((number*2 if name!='Vib' else number)+32768)%65536-32768 for name,number in zip(['Gx','Gy','Gz','Vib'],acc)})
        record=bytearray([0xa5]*72);wire=bytearray()
        for name,kind,position,width in fields:
            data=struct.pack('<'+{'Single':'f','SmallInt':'h','byte':'B'}[kind],values[name]);record[position:position+width]=data;wire+=data
        assert len(wire)==63
        wire.append(functools.reduce(operator.xor,wire[3:],0));packets.append(wire.hex())
        expected += [64,1,0,*wire,*wire,*([0xa5]*192),*record]
        body+=['I:=0;while I<256 do begin PacketBuffer[I]:=$A5;Inc(I);end;',
            'Bytes:=@Packet;I:=0;while I<SizeOf(Packet)do begin Bytes^:=$A5;Inc(Bytes);Inc(I);end;',
            'SentLength:=0;SendCalls:=0;SendFault:=0;']
        body += [name+':='+str(value)+';' for name,value in zip(['TenzoU','TenzoI','Tenzo3','Tenzo1','Tenzo2'],floats)]
        body += [name+':='+str(value)+';' for name,value in zip(['FazCNTRes','OptoCNTRes'],counters)]
        body += [name+':='+str(value)+';' for name,value in zip(['AccX','AccY','AccZ','AccVib'],acc)]
        body += ['RecBufToBuffer(Packet,PacketBuffer);',
            'Results[OutputIndex]:=SentLength;Inc(OutputIndex);Results[OutputIndex]:=SendCalls;Inc(OutputIndex);Results[OutputIndex]:=SendFault;Inc(OutputIndex);',
            'I:=0;while I<64 do begin Results[OutputIndex]:=Captured[I];Inc(I);Inc(OutputIndex);end;',
            'I:=0;while I<256 do begin Results[OutputIndex]:=PacketBuffer[I];Inc(I);Inc(OutputIndex);end;',
            'Bytes:=@Packet;I:=0;while I<SizeOf(Packet)do begin Results[OutputIndex]:=Bytes^;Inc(Bytes);Inc(I);Inc(OutputIndex);end;']
    assert len(expected)==1185
    body+=['Results[OutputIndex]:=$600D0069;']
    prefix='const cOptoCNTCountFilter=25;\n'+declarations+'''
var Results:array[0..1185]of dword;
Packet:tRecBuf;PacketBuffer:tBuffer;Captured:array[0..63]of byte;
TenzoU,TenzoI,Tenzo3,Tenzo1,Tenzo2:Real;FazCNTRes,OptoCNTRes:dword;
AccX,AccY,AccZ,AccVib:integer;SentLength,SendCalls,SendFault:dword;
I,OutputIndex:word;Bytes:^byte;
procedure SendBufUSART1DMA2(p1:^byte;n:dword);
var Index:word;
begin
  Inc(SendCalls);SentLength:=n;
  if p1<>@PacketBuffer then Inc(SendFault);
  if n<>64 then Inc(SendFault)
  else begin Index:=0;while Index<64 do begin Captured[Index]:=p1^;Inc(p1);Inc(Index);end;end;
end;
'''+routines
    action='\n'.join(body)
    sources={'RecordPacketProbe':'program RecordPacketProbe;\n'+prefix+'begin '+action+'while true do;end.',
        'PacketWorker':'unit PacketWorker;var Results:array[0..1185]of dword;procedure Run;implementation\n'+prefix.replace('var Results:array[0..1185]of dword;','var')+'procedure Run;begin '+action+'end;end.',
        'RecordPacketUnitProbe':'program RecordPacketUnitProbe;uses PacketWorker;begin Run();while true do;end.'}
    paths={}
    for name,source in sources.items():
        p=WORK/'inputs'/(name+'.mpas');p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes((source+'\n').replace('\n','\r\n').encode('ascii'));paths[name]=p
    return paths,expected,fragment,packets


def main():
    paths,expected,fragment,packets=prepare()
    tracked=['tests/run_record_members.py','compat/record_members.py','compat/scoped_aliases.py','compat/frontend.py','compat/records.py','compat/callback_project.py','compat/runtime/MikroCompat.pas','tests/run_record_layout.py','tests/run_record_strings.py']
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),'legacySha256':SHA,'fragment':fragment,
        'scope':'Actual CalCRC and RecBufToBuffer executable tokens. UART capture is a model, not peripheral support. Three sensor/counter inputs, 64 transmitted bytes, full buffer/tail and record padding.',
        'cases':CASES,'packets':packets,'expected':expected,'targets':{},'inputHashes':{p.name:native.sizes.sha(p) for p in paths.values()},
        'sourceHashes':{p:native.sizes.sha(ROOT/p) for p in tracked}}
    try:
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target);report['targets'][target.name]={}
            for form,name,units in [('program','RecordPacketProbe',[]),('unit','RecordPacketUnitProbe',['PacketWorker'])]:
                entry=paths[name];unit_paths=[paths[u] for u in units];row=report['targets'][target.name][form]={}
                out,built=native.build_native(compiler,target,entry,unit_paths,libraries=('__Lib_String.emcl',))
                values,stats=native_values(out,built,target,compiler,name,len(expected),MARKER,include_stats=True)
                assert values==expected,(target.name,form,'native',[(i,a,b) for i,(a,b) in enumerate(zip(values,expected)) if a!=b][:10])
                row['native']={'binSha256':built['sha256'],'flashBytes':built['flashBinBytes'],'staticRamBytes':built['staticRamBytes'],'observations':len(values),'execution':stats,'inputs':built['inputHashes']}
                for profile in ('debug','release'):
                    out=WORK/target.name/form/profile;built=apc.build(entry,unit_paths,out,profile,target=target.name)
                    values,stats=observe(out,name,len(expected),MARKER,target)
                    assert values==expected,(target.name,form,profile,[(i,a,b) for i,(a,b) in enumerate(zip(values,expected)) if a!=b][:10])
                    row[profile]={'binSha256':built['sha256'],'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'observations':len(values),'execution':stats}
                print(target.name,form,len(expected),'actual Dev1585 packet observations match',flush=True)
        bad=WORK/'BadMember.mpas';bad.write_bytes(b'program BadMember;type R=record b32:byte;end;var V:dword;\r\nbegin V.b32:=1;end.\r\n')
        out=WORK/'STM32F401RC/program/release';assert (out/'build-result.json').exists()
        try:apc.build(bad,[],out,'release',target='STM32F401RC')
        except CompatibilityError as exc:
            assert exc.code=='MP022' and exc.line==2
            assert not (out/'build-result.json').exists()
            report['negative']={'case':'out-of-range scalar bit despite unrelated record b32','code':exc.code,'line':exc.line,'staleMarkerRemoved':True}
        else:raise AssertionError('Out-of-range scalar bit accepted')
        assert native.sizes.sha(LEGACY)==SHA
        report['status']='passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/record-member-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':main()
