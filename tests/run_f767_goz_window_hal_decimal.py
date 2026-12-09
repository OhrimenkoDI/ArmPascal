"""Replay the preserved HAL DWordToStr using native and ARM Pascal code."""
import hashlib
import json
from pathlib import Path
import re

import apc
import compare_targets as legacy
from compat.corpus import sha,verify_snapshot
from compat.fixes import prepare_fixed_sources
from compat.project import read_source
from compat.targets import get_target
from run_record_layout import execute_target
from run_record_strings import native_values


ROOT=apc.ROOT
WORK=ROOT/'build/f767-window-hal-decimal'
PROJECT=ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window'
HAL=PROJECT/'Ethernet/HAL_STM32F7xx.mpas'
TARGET=get_target('STM32F767ZI')
MARKER=0x600D0072
VALUES=sorted({0,1,7,42,123456789,1234567890,2147483647,2147483648,4294967294,4294967295,
               *(10**n+offset for n in range(1,10) for offset in (-1,0,1))})


def write(path,source):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(source.replace('\r\n','\n').replace('\n','\r\n').encode('cp1251'))
    return path


def fixture(source):
    index=source.lower().index('implementation')
    routines=[]
    for name in ('FillChar','DWordToStr'):
        signatures=list(re.finditer(fr'(?im)^Procedure {name}\s*\([^\r\n]*\);',source))
        if name=='DWordToStr' and len(signatures)!=2:
            signatures=list(re.finditer(fr'(?im)^Procedure {name}\s*\([^\r\n]*\)\s*;',source))
        assert len(signatures)==2 and signatures[0].start()<index<signatures[1].start(),(name,len(signatures))
        end=re.search(r'(?im)^ ?end;',source[signatures[1].end():])
        assert end is not None
        body=source[signatures[1].start():signatures[1].end()+end.end()]
        # Free Pascal requires interface and implementation parameter names to agree.
        header=signatures[1].group()
        routines.append((header,body))
    return 'unit HALDecimal;\n'+''.join(header+'\n' for header,_ in routines)+'implementation\n'+''.join(
        body+'\n' for _,body in routines)+'end.\n'


def main():
    before=verify_snapshot(PROJECT)
    original=read_source(HAL)[0]
    adjusted,_,_=prepare_fixed_sources([HAL],[original],('goz-window-hal-byte-access','goz-window-fillchar'))
    expected=[code for value in VALUES for code in str(value).encode('ascii').ljust(12,b'\0')]
    program=f"""program HALDecimalProbe;
uses HALDecimal;
const Inputs: array[0..{len(VALUES)-1}] of DWord = ({','.join(str(v) for v in VALUES)});
var Results: array[0..{len(expected)}] of DWord;
    Buf: string[11];
    I, J: Word;
begin
  for I := 0 to {len(VALUES)-1} do begin
    for J := 0 to 11 do Buf[J] := #165;
    DWordToStr(Inputs[I],Buf);
    for J := 0 to 11 do Results[I*12+J] := DWord(Byte(Buf[J]));
  end;
  Results[{len(expected)}] := \u0024{MARKER:08X};
  while true do;
end.
"""
    source=write(WORK/'inputs/HALDecimalProbe.mpas',program)
    native_unit=write(WORK/'native-input/HALDecimal.mpas',fixture(original))
    own_unit=write(WORK/'inputs/HALDecimal.mpas',fixture(adjusted[0]))
    legacy.WORK=WORK/'native'
    compiler=legacy.prepare_native(TARGET)
    native,built=legacy.build_native(compiler,TARGET,source,[native_unit],options=('-SSA','-O11111114'),
                                    libraries=('__Lib_String.emcl',))
    reference=native_values(native,built,TARGET,compiler,source.stem,len(expected),MARKER)
    assert reference==expected,next(((i,a,b) for i,(a,b) in enumerate(zip(reference,expected)) if a!=b),None)
    result={'target':TARGET.name,'hardwareAccessed':False,'inputs':VALUES,'bytesPerCase':12,
            'nativeBinSha256':sha(native/(source.stem+'.bin')),
            'nativeListingSha256':sha(native/(source.stem+'.lst')),
            'outputBytesSha256':hashlib.sha256(bytes(reference)).hexdigest(),'profiles':{}}
    for profile in ('debug','release'):
        out=WORK/profile
        built=apc.build(source,[own_unit],out,profile,target=TARGET.name)
        values,_=execute_target(out,source.stem,len(expected),MARKER,TARGET)
        assert values==reference,(profile,values,reference)
        result['profiles'][profile]={'cases':len(VALUES),'outputBytes':len(values),
                                     'binSha256':built['sha256'],'disasmSha256':sha(out/(source.stem+'.disasm.txt'))}
        print(profile,len(VALUES),'decimal cases',len(values),'output bytes',flush=True)
    assert verify_snapshot(PROJECT)==before
    (WORK/'machine.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
