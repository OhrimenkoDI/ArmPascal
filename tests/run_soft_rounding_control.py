"""Explicit SOFT rounding control in test code only; production default unchanged."""
import json
import compare_targets as native
from compat.targets import TARGETS
from run_record_layout import observe
from investigate_float_rounding import VALUES,reference
from emulator_version import engine_info
import apc

ROOT=native.ROOT;WORK=ROOT/'build/soft-rounding-control';MARKER=0x600D0075


def main():
    oracle_path=ROOT/'reports/float-rounding-investigation.json'
    oracle=json.loads(oracle_path.read_text(encoding='utf-8'));assert oracle['status']=='passed'
    for path,digest in oracle['sourceHashes'].items():assert native.sizes.sha(ROOT/path)==digest
    source='''program SoftRoundingControl;
const Samples:array[0..5]of dword=(VALUES);
var Results:array[0..21]of dword;WorkNumber,ScaleValue,ScaledNumber:real;
InputBits,OutputBits:^dword;SampleIndex:word;SavedMode:System.TFPURoundingMode;
procedure RunSeries(Base:word);
begin SampleIndex:=0;while SampleIndex<6 do begin
  InputBits^:=Samples[SampleIndex];ScaledNumber:=WorkNumber*ScaleValue;
  Results[Base+SampleIndex]:=OutputBits^;Inc(SampleIndex);
end;end;
begin InputBits:=@WorkNumber;OutputBits:=@ScaledNumber;ScaleValue:=100000.0;
  SavedMode:=System.softfloat_rounding_mode;
  Results[18]:=Ord(SavedMode);RunSeries(0);
  System.softfloat_rounding_mode:=System.rmTruncate;
  Results[19]:=Ord(System.softfloat_rounding_mode);RunSeries(6);
  System.softfloat_rounding_mode:=SavedMode;
  Results[20]:=Ord(System.softfloat_rounding_mode);RunSeries(12);
  Results[21]:=$600D0075;while true do;
end.
'''.replace('VALUES',','.join('$'+format(v,'08X') for v in VALUES))
    entry=WORK/'inputs/SoftRoundingControl.mpas';entry.parent.mkdir(parents=True,exist_ok=True)
    entry.write_bytes(source.replace('\n','\r\n').encode('ascii'))
    tracked=['tests/run_soft_rounding_control.py','tests/investigate_float_rounding.py',
             'tests/run_record_layout.py','compat/frontend.py','compat/rtl.py',
             'compat/runtime/MikroTypes.pas','fpc-arm/source/rtl/inc/mathh.inc',
             'fpc-arm/source/rtl/inc/softfpu.pp','fpc-arm/source/rtl/arm/mathu.inc']
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
        'oracleSha256':native.sizes.sha(oracle_path),'inputSha256':native.sizes.sha(entry),
        'sourceHashes':{p:native.sizes.sha(ROOT/p) for p in tracked},'targets':{},
        'scope':'Six stored float32 products, default nearest, explicit truncate, restore nearest. Only the test sets SOFT rounding; production startup unchanged.'}
    expected=reference(True)+reference(False)+reference(True)+[0,3,0]
    try:
        for target in TARGETS.values():
            row=report['targets'][target.name]={}
            for profile in ('debug','release'):
                out=WORK/target.name/profile;built=apc.build(entry,[],out,profile,target=target.name,fpu='soft')
                values,stats=observe(out,entry.stem,21,MARKER,target)
                assert values==expected,(target.name,profile,values,expected)
                offset=0 if target.cpu=='cortex-m0plus' else 6
                assert values[offset:offset+6]==oracle['targets'][target.name]['native']['values']
                row[profile]={'values':values,'binSha256':built['sha256'],'execution':stats,'selectedModeMatchesNative':True}
            print(target.name,'nearest -> truncate -> nearest verified; selected products match native',flush=True)
        report['status']='passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/soft-rounding-control.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':main()
