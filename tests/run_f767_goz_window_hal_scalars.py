"""Compare every scalar value in the GOZ-Window HAL constant block."""
import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import apc
import compare_targets as legacy
from compat.corpus import sha, verify_snapshot
from compat.frontend import tokenize, translate
from compat.goz_window_hal_scalar_constants import FIX, TARGET, declarations, lower
from compat.project import read_source
from compat.targets import get_target
from run_record_layout import execute_target
from run_record_strings import native_values


ROOT=apc.ROOT
WORK=ROOT/'build/f767-window-hal-scalars'
PROJECT=ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window'
HAL=PROJECT/'Ethernet/HAL_STM32F7xx.mpas'
CORE=get_target(TARGET)
MARKER=0x600D0071


def write(path,source):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(source.replace('\r\n','\n').replace('\n','\r\n').encode('cp1251'))
    return path


def translate_fixture(source, path, **kwargs):
    if Path(path).stem.lower()=='hal_stm32f7xx':
        kwargs['goz_window_hal_scalars']=True
    return translate(source,path,**kwargs)


def main():
    before=verify_snapshot(PROJECT)
    source=read_source(HAL)[0]
    tokens=[t for t in tokenize(source) if t.kind not in ('comment','space')]
    rows=declarations(tokens)
    _,normalized=lower(tokens)
    assert len(rows)==2132 and len(normalized)==539
    keys=[t.text.lower() for t in tokens]
    start=keys.index('const')
    stop=keys.index('type',start)
    block=source[tokens[start].start:tokens[stop].start]
    unit=write(WORK/'inputs/HAL_STM32F7xx.mpas','unit HAL_STM32F7xx;\n'+block+'type TProbeDWord = DWord;\nimplementation\nend.\n')
    names=[token.text for token,*_ in rows]
    converted=[(name.text,kind) for name,kind,_,_ in rows if name.text.lower() in normalized]
    checks=[*names,*(f'SizeOf({name})' for name,_ in converted)]
    program=['program HalScalarProbe;','uses HAL_STM32F7xx;',
             f'var Results: array[0..{len(checks)}] of DWord;','begin']
    program.extend(f'  Results[{i}] := DWord({expr});' for i,expr in enumerate(checks))
    program.extend((f'  Results[{len(checks)}] := \u0024{MARKER:08X};','  while true do;','end.'))
    main_source=write(WORK/'inputs/HalScalarProbe.mpas','\n'.join(program)+'\n')
    legacy.WORK=WORK/'native'
    compiler=legacy.prepare_native(CORE)
    out,built=legacy.build_native(compiler,CORE,main_source,[unit],options=('-SSA','-O11111114'))
    native=native_values(out,built,CORE,compiler,main_source.stem,len(checks),MARKER)
    expected_sizes=[4 if kind=='dword' else 2 for _,kind in converted]
    assert native[len(names):]==expected_sizes
    sample={name.lower():value for name,value in zip(names,native)}
    expected={'periph_base':0x40000000,'apb1periph_base':0x40000000,'apb2periph_base':0x40010000,
              'ahb1periph_base':0x40020000,'eth_dma_base':0x40029000,'dma2_stream7':0x400264B8,
              'gpiog':0x40021800,'rcc':0x40023800,'scb_dccisw_way_msk':0xc0000000}
    assert {name:sample[name] for name in expected}==expected
    result={'target':TARGET,'fix':FIX,'hardwareTested':False,'originalConstants':len(names),
            'normalizedConstants':len(normalized),'typeWidthChecks':len(converted),
            'sample':expected,'nativeBinSha256':sha(out/'HalScalarProbe.bin'),
            'nativeListingSha256':sha(out/'HalScalarProbe.lst'),
            'valueSha256':hashlib.sha256(json.dumps(native).encode()).hexdigest(),'profiles':{}}
    for profile in ('debug','release'):
        out=WORK/profile
        with patch.object(apc,'translate',side_effect=translate_fixture):
            built=apc.build(main_source,[unit],out,profile,target=TARGET,libraries=['nvic-f767'])
        values,_=execute_target(out,main_source.stem,len(checks),MARKER,CORE)
        mismatches=[(name,a,b) for name,a,b in zip(checks,native,values) if a!=b]
        assert not mismatches,mismatches[:20]
        result['profiles'][profile]={'valuesAndWidths':len(values),
                                     'binSha256':built['sha256'],'disasmSha256':sha(out/'HalScalarProbe.disasm.txt')}
        print(profile,len(values),'matched native scalar values and widths',flush=True)
    assert verify_snapshot(PROJECT)==before
    (WORK/'machine.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
