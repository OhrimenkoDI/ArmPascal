"""Known-bit multiplication exposes native M4/M7 FPSCR rounding versus FPC SOFT."""
import json,struct
import compare_targets as native
from compat.targets import TARGETS
from run_record_layout import observe
from run_record_strings import native_values
from emulator_version import engine_info
import apc

ROOT=native.ROOT;WORK=ROOT/'build/float-rounding-investigation';MARKER=0x600D0072
VALUES=[0x3c23d70a,0x38d1b717,0x3727c5ac,0xbc23d70a,0xb8d1b717,0xb727c5ac]


def reference(nearest):
    result=[]
    for raw in VALUES:
        value=struct.unpack('<f',struct.pack('<I',raw))[0]*100000
        encoded=struct.unpack('<I',struct.pack('<f',value))[0]
        rounded=struct.unpack('<f',struct.pack('<I',encoded))[0]
        if not nearest and abs(rounded)>abs(value):encoded-=1
        result.append(encoded)
    return result


def main():
    source='''program FloatRoundingProbe;
const Samples:array[0..5]of dword=(VALUES);
var Results:array[0..6]of dword;WorkNumber,ScaleValue,ScaledNumber:real;
InputBits,OutputBits:^dword;SampleIndex:word;
begin
  InputBits:=@WorkNumber;OutputBits:=@ScaledNumber;ScaleValue:=100000.0;SampleIndex:=0;
  while SampleIndex<6 do begin
    InputBits^:=Samples[SampleIndex];ScaledNumber:=WorkNumber*ScaleValue;
    Results[SampleIndex]:=OutputBits^;Inc(SampleIndex);
  end;
  Results[6]:=$600D0072;while true do;
end.
'''.replace('VALUES',','.join('$'+format(v,'08X') for v in VALUES))
    entry=WORK/'inputs/FloatRoundingProbe.mpas';entry.parent.mkdir(parents=True,exist_ok=True)
    entry.write_bytes(source.replace('\n','\r\n').encode('ascii'))
    tracked=['tests/investigate_float_rounding.py','compat/runtime/MikroTypes.pas','tests/run_record_layout.py','tests/run_record_strings.py']
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),'inputBits':VALUES,
        'nearestEven':reference(True),'towardZero':reference(False),'inputSha256':native.sizes.sha(entry),
        'sourceHashes':{p:native.sizes.sha(ROOT/p) for p in tracked},'targets':{},
        'scope':'Six stored float32 inputs multiplied by stored float32 100000. Raw result bits; not a timing benchmark.'}
    try:
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target);out,built=native.build_native(compiler,target,entry,[])
            values=native_values(out,built,target,compiler,entry.stem,6,MARKER)
            assert values==reference(target.cpu=='cortex-m0plus'),(target.name,values)
            row=report['targets'][target.name]={'native':{'values':values,'binSha256':built['sha256'],'compilerInputs':built['inputHashes']}}
            for profile in ('debug','release'):
                out=WORK/target.name/profile;built=apc.build(entry,[],out,profile,target=target.name)
                actual,stats=observe(out,entry.stem,6,MARKER,target)
                assert actual==reference(True),(target.name,profile,actual)
                row[profile]={'values':actual,'binSha256':built['sha256'],'matchesNative':actual==values}
            print(target.name,'native',list(map(hex,values)),'ARM Pascal',list(map(hex,actual)),flush=True)
        report['status']='passed';report['conclusion']='Expected compatibility gap reproduced: native G030 and FPC SOFT round to nearest; native M4/M7 startup selects toward-zero.'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/float-rounding-investigation.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':main()
