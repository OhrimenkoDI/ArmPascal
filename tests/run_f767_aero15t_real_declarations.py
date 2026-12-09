"""Check the admitted Aero15t declarations on neutral geometry inputs."""

import json

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.aero15t_real_declarations import FIX, SOURCES
from compat.corpus import sha
from compat.targets import get_target
from run_dma_config import write
from run_record_strings import native_values


WORK = apc.ROOT / 'build/f767-aero15t-real-declarations'
TARGET = get_target('STM32F767ZI')
NAME, MARKER = 'GeometryRealProbe', 0x600D0076
SNAPSHOT = apc.ROOT / 'legacy-snapshots/autonomy-20261206/Aero15t'
UNITS = [SNAPSHOT/'Model/uModelData.mpas', SNAPSHOT/'Libs/uGeometry.mpas']
CASES = (
    (0,0,3,4,3,3,True), (0,0,3,4,-3,-4,True), (0,0,3,4,-3,-4,False),
    (0,0,3,4,6,8,True), (0,0,0,1,4,1,True), (1,1,1,1,4,2,True),
)


def program():
    body = []
    variables = ('L.px0','L.py0','L.px1','L.py1','P.px','P.py')
    for index,case in enumerate(CASES):
        body.extend(f'  {key} := {value}.0;' for key,value in zip(variables,case[:6]))
        word = 4+5*index
        body.extend(('  CosResult := -99.0; SinResult := -99.0; Q.px := -99.0; Q.py := -99.0;',
                     f'  if ClosestPointOnLine(L,P,Q,CosResult,SinResult,{str(case[6])}) then Results[{word}]:=1'
                     f' else Results[{word}]:=0;'))
        body.extend(f'  memcpy(@Results[{word+n}],@{value},4);'
                    for n,value in enumerate(('CosResult','SinResult','Q.px','Q.py'),1))
    marker = 4+5*len(CASES)
    return f'''program {NAME};
uses uModelData, uGeometry;
var L:TLine;
    P,Q:TPoint;
    CosResult,SinResult,Gain,RootInput,RootOutput:Real;
    Results:array[0..{marker}] of DWord;
begin
  Results[0] := SizeOf(cACCErul);
  Results[1] := SizeOf(CosResult);
  Gain := cACCErul * 4.0;
  memcpy(@Results[2],@Gain,4);
  RootInput := 25.0;
  RootOutput := Sqrt(RootInput);
  memcpy(@Results[3],@RootOutput,4);
{chr(10).join(body)}
  Results[{marker}] := $600D0076;
  while true do;
end.
'''


def main():
    directory = WORK/'inputs'
    directory.mkdir(parents=True,exist_ok=True)
    source = write(directory/(NAME+'.mpas'),program())
    assert {unit.stem.casefold():sha(unit) for unit in UNITS} == SOURCES
    native.WORK = WORK/'native'
    compiler = native.prepare_native(TARGET)
    reference, metadata = native.build_native(compiler,TARGET,source,UNITS,libraries=('__Lib_String.emcl','__Lib_Trigon.emcl'))
    count = 4+5*len(CASES)
    expected = native_values(reference,metadata,TARGET,compiler,NAME,count,MARKER)
    assert expected[:3] == [4,4,0x41200000], expected[:3]
    assert expected[4::5] == [1,1,1,1,1,0], expected
    assert expected[3] == 0x40A00000, hex(expected[3])
    listing = (reference/(NAME+'.lst')).read_text(encoding='cp1251')
    start = listing.index('_ClosestPointOnLine:')
    math = listing[start:].split('; end of _ClosestPointOnLine',1)[0]
    assert 'VMUL.F32' in math and 'VSTR.32' in math and '.F64' not in math
    report = {'nativeSha256':metadata['sha256']}
    for profile in ('debug','release'):
        out = WORK/profile
        built = apc.build(source,UNITS,out,profile,target=TARGET.name,fixes=(FIX,))
        values,_ = execute_target(out,NAME,count,MARKER,TARGET)
        assert values[:4] == [4,4,0x41200000,0x40A00000], values[:4]
        assert values[4::5] == expected[4::5], values
        assert values[5:7] == [0x3F19999A,0x3F4CCCCD], values[5:7]
        differences = [i for i,(current,reference) in enumerate(zip(values,expected)) if current != reference]
        assert all(abs(values[i]-expected[i]) == 1 for i in differences), (profile,values,expected)
        report[profile] = {'flashBytes':built['flashBytes'], 'sha256':built['sha256'], 'values':values,
                           'nativeValues':expected, 'oneUlpDifferences':differences}
        print(profile,count,'words checked,',len(differences),'single-ULP differences')
    (WORK/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
