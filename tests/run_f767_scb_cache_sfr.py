"""Verify the exact SCB cache register lowering in two F767 ARM profiles."""
import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import apc
import run_f767_eth_mmio_strategy as mmio
from compat.dwt_sfr_f767 import FIX as DWT_FIX
from compat.fixes import GOZ_WINDOW_HAL_SHA256
from compat.project import read_source
from compat.scb_cache_sfr_f767 import FIX, REGISTERS, TARGET
from emulator_version import engine_info


ROOT = Path(__file__).resolve().parents[1]
HAL = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet/HAL_STM32F7xx.mpas'
WORK = ROOT/'build/f767-scb-sfr'
BASE = 0xE000E000
PROGRAM = """program SCBProbe;
uses HAL_STM32F7xx;
begin Exercise; while true do; end.
"""
CHECK = """var SCBResults:array[0..1] of DWord;
Procedure Exercise;
implementation
Procedure Exercise;
begin
  SCBResults[0]:=SCB_CCSIDR;
  SCB_CSSELR.B1:=0;
  SCBResults[1]:=SCB_CSSELR;
  SCB_CSSELR:=0;
  SCB_ICIALLU:=0;
  SCB_DCISW:=$40000020;
  SCB_DCCISW:=$80000040;
end;
end.
"""


def fixture():
    assert hashlib.sha256(HAL.read_bytes()).hexdigest() == GOZ_WINDOW_HAL_SHA256
    source = read_source(HAL)[0]
    dwt = source[source.index('unit HAL_STM32F7xx;'):source.index('Var\r\n  ccsidr')]
    first = source.index(' SCB_CCSIDR   : dword;')
    stop = source.index('\r\n', source.index(' SCB_BPIALL   : dword;'))
    return dwt+'var\r\n'+source[first:stop]+'\r\n'+CHECK.replace('\n','\r\n')


def values_and_trace(offsets, cache_id, selector):
    stripped = selector & ~2
    events = [
        ('read','scb_ccsidr',cache_id),('read','scb_csselr',selector),
        ('write','scb_csselr',stripped),('read','scb_csselr',stripped),('write','scb_csselr',0),
        ('write','scb_iciallu',0),('write','scb_dcisw',0x40000020),('write','scb_dccisw',0x80000040),
    ]
    return {'returned':True,'trace':[[op,offsets[name],4,value] for op,name,value in events],
            'values':[cache_id,stripped]}


def main():
    source = WORK/'inputs/SCBProbe.mpas'
    source.parent.mkdir(parents=True,exist_ok=True)
    source.write_bytes(PROGRAM.replace('\n','\r\n').encode('ascii'))
    unit = source.with_name('HAL_STM32F7xx.mpas')
    unit.write_bytes(fixture().encode('ascii'))
    unit_sha = hashlib.sha256(unit.read_bytes()).hexdigest()
    offsets = {name:address-BASE for name,address,direction in REGISTERS if direction}
    matrix = {
        'preserveOtherBits': (0xF00FE019,0x0B),
        'unchangedWhenClear': (0x701FE00A,0x04),
    }
    report = {'target':TARGET,'halSourceSha256':GOZ_WINDOW_HAL_SHA256,'fixtureSha256':unit_sha,
              'hardwareTested':False,'emulator':engine_info(),'baseAddress':'0xE000E000','profiles':{}}
    for profile in ('debug','release'):
        out = WORK/profile
        # Pin the extracted declarations in this probe. The full import
        # separately validates the unmodified snapshot's SHA.
        with patch('compat.fixes.GOZ_WINDOW_HAL_SHA256',unit_sha):
            built = apc.build(source,[unit],out,profile,target=TARGET,fixes=(DWT_FIX,FIX))
        name = source.stem
        image = (out/(name+'.bin')).read_bytes()
        symbols = [parts for line in (out/(name+'.symbols.txt')).read_text().splitlines()
                   if len(parts:=line.split()) == 3]
        result, = (int(parts[0],16) for parts in symbols if parts[2].endswith('_$$_SCBRESULTS'))
        entry, = (int(parts[0],16) for parts in symbols if parts[2] == 'HAL_STM32F7XX_$$_EXERCISE')
        results = {}
        for label,(cache_id,selector) in matrix.items():
            buses = {'scb_ccsidr':[cache_id],'scb_csselr':[selector,selector&~2]}
            with patch.object(mmio,'BASE',BASE), patch.object(mmio,'BUSES',buses):
                row = mmio.observe(image,entry,result,offsets,2)
            assert row == values_and_trace(offsets,cache_id,selector), (profile,label,row)
            results[label] = row
        generated = (out/'generated/HAL_STM32F7xx.pas').read_text(encoding='ascii')
        assert generated.count('{$OPTIMIZATION NOCSE}') == 1
        assert all(f'absolute ${address:08X}' not in generated for _,address,direction in REGISTERS if not direction)
        assert all(f'System.LongWord absolute ${BASE+offset:08X};' in generated for offset in offsets.values())
        assembly = out/(name+'.disasm.txt')
        report['profiles'][profile] = {'binSha256':built['sha256'],'cases':results,
                                       'disassemblySha256':hashlib.sha256(assembly.read_bytes()).hexdigest()}
    (ROOT/'reports/f767-scb-cache-sfr-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print('Five SCB register addresses and exact 32-bit read/write sequences passed in both ARM profiles')


if __name__ == '__main__':
    main()
