"""Compare the Aero15t vector and StatePoint routines in mPARM and ARM Pascal."""

import json
import re
from unittest.mock import patch

import apc
import compare_targets as legacy
from audit_f767_legacy_double import CORE, sha, write
from compat.goz_window_strtofloat import AERO_SOURCE_SHA
from compat.goz_window_vector_real import AERO_FIX
from run_f767_goz_uart import read_symbols
from run_f767_goz_window_vector_real import collect
from run_goz_g2t_compile_with import extract_routine
from run_record_layout import observe
from run_record_strings import native_values


WORK = apc.ROOT / 'build/aero15t-vector-real'
SOURCE = apc.ROOT / 'legacy-snapshots/autonomy-20261206/Aero15t/Libs/uLibProc.mpas'
NAME, MARKER = 'AeroVectorRealProbe', 0x600D0073
PROBE = '''program AeroVectorRealProbe;
uses uLibProc;
var Results: array[0..6] of DWord;
    CosValue, SinValue, Value: Real;
begin
  CosSinBetween2Vectors(1.0,0.0,0.0,1.0,CosValue,SinValue);
  if (CosValue=0.0) and (SinValue=1.0) then Results[0]:=41;
  CosSinBetween2Vectors(1.0,0.0,0.0,-1.0,CosValue,SinValue);
  if (CosValue=0.0) and (SinValue=-1.0) then Results[1]:=42;
  CosSinBetween2Vectors(0.0,0.0,1.0,0.0,CosValue,SinValue);
  if (CosValue=1.0) and (SinValue=0.0) then Results[2]:=43;
  Value:=StatePoint(0.0,0.0,1.0,0.0,0.0,1.0);
  if Value=-1.0 then Results[3]:=44;
  Value:=StatePoint(2.0,3.0,6.0,9.0,4.0,5.0);
  if Value=4.0 then Results[4]:=45;
  Value:=StatePoint(0.0,0.0,0.5,0.75,0.5,0.75);
  if Value=0.0 then Results[5]:=46;
  Results[6]:=$600D0073;
  while true do;
end.
'''


def verify_state_listing(listing, start_label):
    start = listing.index(start_label)
    if start_label.startswith('_'):
        last = listing.index('; end of _StatePoint', start)
    else:
        last = listing.index('\n\n', start)
    code = listing[start:last].lower()
    assert sum(code.count(op) for op in ('vsub.f32', 'vmul.f32')) == 7, code
    assert '.f64' not in code, code


def main():
    assert sha(SOURCE) == AERO_SOURCE_SHA
    source = SOURCE.read_bytes().decode('cp1251').replace('\r\n', '\n')
    methods = (extract_routine(source,'procedure','CosSinBetween2Vectors'),
               extract_routine(source,'function','StatePoint'))
    headers = [method.splitlines()[0] for method in methods]
    unit = write(WORK / 'inputs/uLibProc.mpas',
                 '\n'.join(['unit uLibProc;',*headers,'implementation',*methods,'end.','']))
    entry = write(WORK / 'inputs' / f'{NAME}.mpas', PROBE)
    legacy.WORK = WORK / 'native'
    compiler = legacy.prepare_native(CORE)
    native_out, native_build = legacy.build_native(compiler,CORE,entry,[unit],
        options=('-SSA','-O11111114'),libraries=('__Lib_Trigon.emcl',))
    expected = native_values(native_out,native_build,CORE,compiler,NAME,6,MARKER)
    assert expected == [41,42,43,44,45,46], expected
    listing_file = native_out / f'{NAME}.lst'
    verify_state_listing(listing_file.read_text(encoding='cp1251'), '_StatePoint:')
    symbols = {row['name'].lower():row['address'] for row in native_build['symbols']}
    image = (native_out / f'{NAME}.bin').read_bytes()
    flash = legacy.machine(CORE,compiler)['flashBase']
    roots = (0,1,0x3F800000,0x40000000,0xBF800000,0x7FC12345)
    oracle = collect(image,flash,symbols['_main'],symbols['_sqrt'],
                     symbols['_cossinbetween2vectors'],roots,mparm=True)
    records = {}
    for profile in ('debug','release'):
        out = WORK / profile
        with patch.dict('compat.goz_window_vector_real.PROFILES',{AERO_FIX:sha(unit)}):
            build = apc.build(entry,[unit],out,profile,target=CORE.name,fixes=(AERO_FIX,))
        result, _ = observe(out,NAME,6,MARKER,CORE)
        assert result == expected, (profile,result)
        listing = out / f'{NAME}.disasm.txt'
        text = listing.read_text(encoding='ascii')
        state_entry, = re.findall(r'<(ULIBPROC_\$\$_STATEPOINT\$[^>]+)>:',text)
        verify_state_listing(text, '<'+state_entry+'>:')
        symbols = read_symbols(out / f'{NAME}.symbols.txt')
        vector, = (value for label,value in symbols.items() if label.startswith('ULIBPROC_$$_COSSINBETWEEN2VECTORS$'))
        root = symbols['APCGOZWINDOWREAL_$$_LEGACYVECTORSQRT$SINGLE$$SINGLE']
        measured = collect((out / f'{NAME}.bin').read_bytes(),CORE.flash_base,
                           symbols['PASCALMAIN'],root,vector,roots)
        for expected_rows, actual_rows in zip(oracle,measured,strict=True):
            for native_row, arm_row in zip(expected_rows,actual_rows,strict=True):
                assert native_row == arm_row, (profile,native_row,arm_row)
        records[profile] = {'flashBytes':build['flashBytes'], 'sha256':build['sha256'],
                            'vectorCases':len(measured[1]), 'sqrtCases':len(measured[0]), 'pascalResults':result}
        print(profile,len(measured[1]),'vector traces and six Pascal results match mPARM')
    report = {'hardwareTested':False, 'sourceSha256':sha(SOURCE), 'nativeListingSha256':sha(listing_file),
              'nativeBinSha256':native_build['sha256'], 'profiles':records}
    (WORK / 'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
