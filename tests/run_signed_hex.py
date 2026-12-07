"""Signed 32-bit HEX formatting, exact and oversized buffers, source-unit VAR ABI."""
import json,random
from pathlib import Path
import compare_targets as native
from compat.targets import TARGETS
from compat.frontend import CompatibilityError
from run_record_layout import observe
from run_record_strings import native_values
from run_strings import execute
from emulator_version import engine_info
import apc

ROOT=native.ROOT;WORK=ROOT/'build/signed-hex-tests';MARKER=0x600D0067
VALUES=[0,1,-1,2,-2,15,-15,16,-16,255,-255,256,-256,32767,32768,-32768,-32769,
        65535,65536,-65536,-65537,2147483647,-2147483648,-2147483647,0x12345678,-0x12345678]
rng=random.Random(0x1585);VALUES += [rng.randrange(-2147483648,2147483648) for _ in range(12)]
EXPECTED=[]
for value in VALUES:
    raw=f'{value & 0xFFFFFFFF:08X}'.encode('ascii')+b'\0'
    EXPECTED.extend(raw+raw+b'ZZZ\0'+raw)


def prepare():
    helper='''unit SignedHexHelper;
procedure FormatSigned(Number:LongInt;var Dest:string);
implementation
procedure FormatSigned(Number:LongInt;var Dest:string);
begin LongIntToHex(Number,Dest);end;
end.
'''
    main='''program SignedHexProbe;
uses SignedHexHelper;
const Samples:array[0..LAST]of LongInt=(VALUES);
var Results:array[0..COUNT]of dword;
    Exact:string[8];WideText:string[12];OffsetBuffer:array[2..9]of char;
    I,J,OutputIndex:word;SignedNumber:LongInt;
begin
  OutputIndex:=0;I:=0;
  while I<=LAST do begin
    SignedNumber:=Samples[I];Exact:='XXXXXXXX';WideText:='ZZZZZZZZZZZZ';OffsetBuffer:='YYYYYYYY';
    LongIntToHex(SignedNumber,Exact);
    FormatSigned(SignedNumber,WideText);
    LongIntToHex(SignedNumber,OffsetBuffer);
    J:=0;while J<9 do begin Results[OutputIndex]:=Exact[J];Inc(J);Inc(OutputIndex);end;
    J:=0;while J<13 do begin Results[OutputIndex]:=WideText[J];Inc(J);Inc(OutputIndex);end;
    J:=2;while J<11 do begin Results[OutputIndex]:=Byte(OffsetBuffer[J]);Inc(J);Inc(OutputIndex);end;
    Inc(I);
  end;
  Results[COUNT]:=$600D0067;while true do;
end.
'''.replace('LAST',str(len(VALUES)-1)).replace('VALUES',','.join(str(v) for v in VALUES)).replace('COUNT',str(len(EXPECTED)))
    paths=[]
    for name,text in [('SignedHexProbe',main),('SignedHexHelper',helper)]:
        p=WORK/'inputs'/(name+'.mpas');p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(text.replace('\n','\r\n').encode('ascii'));paths.append(p)
    return paths


def main(native_only=False):
    source,unit=prepare()
    tracked=['tests/run_signed_hex.py','compat/frontend.py','compat/strings.py','compat/runtime/MikroStrings.pas','tests/run_record_layout.py','tests/run_record_strings.py','tests/run_strings.py']
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),'values':VALUES,'expected':EXPECTED,
        'sourceHashes':{p:native.sizes.sha(ROOT/p) for p in tracked},'targets':{},'negative':[],
        'inputHashes':{p.name:native.sizes.sha(p) for p in [source,unit]},
        'scope':'Signed32 boundaries and seeded values; exact string, oversized string through another source unit VAR string, nonzero Char buffer. All output bytes including NUL and untouched tail.'}
    try:
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target)
            out,built=native.build_native(compiler,target,source,[unit])
            vals,native_stats=native_values(out,built,target,compiler,source.stem,len(EXPECTED),MARKER,include_stats=True)
            assert vals==EXPECTED,(target.name,'native',next((i,a,b) for i,(a,b) in enumerate(zip(vals,EXPECTED)) if a!=b))
            row=report['targets'][target.name]={'native':{'binSha256':built['sha256'],'flashBytes':built['flashBinBytes'],'staticRamBytes':built['staticRamBytes'],'observations':len(vals),'execution':native_stats,'inputs':built['inputHashes']}}
            if not native_only:
                for profile in ('debug','release'):
                    out=WORK/target.name/profile;built=apc.build(source,[unit],out,profile,target=target.name)
                    vals,stats=observe(out,source.stem,len(EXPECTED),MARKER,target)
                    assert vals==EXPECTED,(target.name,profile)
                    row[profile]={'binSha256':built['sha256'],'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'observations':len(vals),'execution':stats}
            print(target.name,len(EXPECTED),'signed HEX bytes match',flush=True)
        if not native_only:
            bad=WORK/'BadHex.mpas';bad.write_bytes(b'program BadHex;\r\nvar Dest:string[7];\r\nbegin LongIntToHex(-1,Dest);end.\r\n')
            out=WORK/'STM32F401RC/release';assert (out/'build-result.json').exists()
            try:apc.build(bad,[],out,'release',target='STM32F401RC')
            except CompatibilityError as exc:
                assert exc.code=='MP016' and exc.line==3,(exc.code,exc.line)
                assert not (out/'build-result.json').exists()
                report['negative'].append({'case':'short fixed string','code':exc.code,'line':exc.line,'staleMarkerRemoved':True})
            else:raise AssertionError('Too-small fixed HEX destination accepted')
            bad=WORK/'HexBoundsProbe.mpas'
            bad.write_bytes(b'''program HexBoundsProbe;
var Results:array[0..1]of dword;Dest:string[2];
procedure CheckedHex(var Target:string);
begin LongIntToHex(-1,Target);end;
begin Dest[0]:=88;Dest[1]:=89;Dest[2]:=90;Results[0]:=123;
CheckedHex(Dest);Results[1]:=$600D0067;while true do;end.
'''.replace(b'\n',b'\r\n'))
            for profile in ('debug','release'):
                out=WORK/('bounds-'+profile);apc.build(bad,[],out,profile,target='STM32G030F6')
                vals,cpu,symbols=execute(out,bad.stem,1,MARKER,expect_halt=True)
                assert vals==[123]
                address=next(v for k,v in symbols.items() if k.endswith('_$$_DEST'))
                assert bytes(cpu.mem_read(address,3))==b'XYZ'
                report['negative'].append({'case':'short open string','profile':profile,'haltedBeforeAnyStore':True})
        report['status']='native-passed' if native_only else 'passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/signed-hex-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    import sys
    main('--native-only' in sys.argv)
