"""Verify exact GOZ-Window DWT core MMIO accesses in mPARM and ARM Pascal."""
import hashlib
import json
from pathlib import Path
import struct
from unittest.mock import patch

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ

import apc
import compare_targets as legacy
import run_dma_config as config
import run_record_strings as native_execution
from compat.dwt_sfr_f767 import FIX, REGISTERS, TARGET
from compat.fixes import GOZ_WINDOW_HAL_SHA256
from compat.project import read_source
from compat.targets import TARGETS
from emulator_version import engine_info


ROOT = Path(__file__).resolve().parents[1]
HAL = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet/HAL_STM32F7xx.mpas'
WORK = ROOT/'build/f767-dwt-sfr'
ABSTRACT_DEVICE = TARGETS[TARGET]
CTRL,COUNT,DEMCR = (address for _,address,_ in REGISTERS)
PROGRAM = f"""program DWTSFRProbe;
uses HAL_STM32F7xx;
var Results:array[0..2] of DWord;
begin
  DWT_Init; DWT_Reset;
  Results[0]:=DWT_Count;
  Results[1]:=ObserveTwoCounts;
  Results[2]:=${config.MARKER:08X};
  while true do;
end.
"""
DECLARATIONS = """Procedure DWT_Init;
Procedure DWT_Reset;
Function DWT_Count:DWord;
Function ObserveTwoCounts:DWord;
"""
DOUBLE_READ = """Function ObserveTwoCounts:DWord;
begin
  Result:=DWT_CYCNT xor DWT_CYCNT;
end;
"""


def snapshot_probe():
    raw = HAL.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == GOZ_WINDOW_HAL_SHA256
    source = read_source(HAL)[0]
    start = source.index('unit HAL_STM32F7xx;')
    stop = source.index('Var\r\n  ccsidr',start)
    routines = source.index('Procedure DWT_Init;',source.lower().index('implementation'))
    end = source.index('// Timer',routines)
    return (source[start:stop] + DECLARATIONS.replace('\n','\r\n')+'implementation\r\n'+source[routines:end]
            +DOUBLE_READ.replace('\n','\r\n')+'end.\r\n')


def sequence(debug_bits, ctrl_bits, measured, first, second):
    events = [
        ('read',DEMCR,4,debug_bits),('write',DEMCR,4,debug_bits|0x01000000),
        ('write',COUNT,4,0),('read',CTRL,4,ctrl_bits),('write',CTRL,4,ctrl_bits|1),
        ('read',COUNT,4,measured),('read',CTRL,4,ctrl_bits|1),('write',CTRL,4,ctrl_bits&~1),
        ('read',COUNT,4,first),('read',COUNT,4,second),
    ]
    return events,[measured,first^second]


def native_result(out, built, compiler, name, events):
    original = native_execution.Uc
    seen = []

    def factory(*args):
        cpu = original(*args)
        run = cpu.emu_start

        def peripheral(current,access,address,width,data,_user):
            operation = 'read' if access == UC_MEM_READ else 'write'
            event = events[len(seen)]
            assert event[:3] == (operation,address,width), (operation,address,width,event)
            if operation == 'read':
                current.mem_write(address,struct.pack('<I',event[3]))
            else:
                assert data == event[3], (event,data)
            seen.append(event)

        def start(*args,**kwargs):
            cpu.mem_map(0xE0001000,0x1000)
            cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,peripheral,begin=CTRL,end=COUNT+3)
            cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,peripheral,begin=DEMCR,end=DEMCR+3)
            return run(*args,**kwargs)

        cpu.emu_start = start
        return cpu

    with patch('run_record_strings.Uc',side_effect=factory):
        values = native_execution.native_values(out,built,ABSTRACT_DEVICE,compiler,name,2,config.MARKER)
    assert seen == events, (seen,events)
    return values


def native_build(source, unit):
    legacy.WORK = WORK/'native-unmodified-map'
    compiler = legacy.prepare_native(ABSTRACT_DEVICE)
    options = ('-SSA','-O11111114')
    expected_error = "Bad absolute address 'DEMCR'"
    try:
        legacy.build_native(compiler,ABSTRACT_DEVICE,source,[unit],options=options)
    except RuntimeError as error:
        assert expected_error in str(error), error
    else:
        raise AssertionError('The unmodified mPARM map unexpectedly linked DEMCR')
    link_map = compiler/'Defs/STM32F767ZI.mlk'
    raw = link_map.read_bytes()
    newline = b'\r\n' if b'\r\n' in raw else b'\n'
    end = b'\t</SFR>'
    assert raw.count(end) == 1
    ranges = ((CTRL,COUNT+3),(DEMCR,DEMCR+3))
    scopes = []
    for low,high in ranges:
        scopes.extend((b'\t\t<SCOPE>',f'\t\t\t<MIN_ADDR>0x{low:08X}</MIN_ADDR>'.encode('ascii'),
                       f'\t\t\t<MAX_ADDR>0x{high:08X}</MAX_ADDR>'.encode('ascii'),b'\t\t</SCOPE>'))
    patched = raw.replace(end,newline.join([*scopes,end]),1)
    link_map.write_bytes(patched)
    legacy.WORK = WORK/'native'
    out,built = legacy.build_native(compiler,ABSTRACT_DEVICE,source,[unit],options=options)
    evidence = {'unmodifiedDiagnostic':expected_error,'originalSha256':hashlib.sha256(raw).hexdigest(),
                'oracleSha256':hashlib.sha256(patched).hexdigest(),
                'addedRanges':[[f'0x{low:08X}',f'0x{high:08X}'] for low,high in ranges]}
    return out,built,compiler,evidence


def main():
    source = config.write(WORK/'inputs/DWTSFRProbe.mpas',PROGRAM)
    text = snapshot_probe()
    unit = source.with_name('HAL_STM32F7xx.mpas')
    unit.write_bytes(text.encode('ascii'))
    unit_hash = hashlib.sha256(unit.read_bytes()).hexdigest()
    cases = {
        'cold': sequence(0x100,0x1234,0xFFFFFFFE,1,3),
        'enabled': sequence(0x01000107,0xF2001131,0x00010203,0x12345678,0x89ABCDEF),
    }
    out,built,compiler,map_evidence = native_build(source,unit)
    native_checks = {}
    for label,(events,expected) in cases.items():
        values = native_result(out,built,compiler,source.stem,events)
        assert values == expected, (label,values)
        native_checks[label] = values
    report = {
        'target':TARGET,'halSourceSha256':GOZ_WINDOW_HAL_SHA256,'fixtureSha256':unit_hash,
        'hardwareTested':False,'emulator':engine_info(),
        'native':{'binSha256':built['sha256'],'compilerSha256':built['inputHashes']['mPARM.exe'],
                  'listingSha256':hashlib.sha256((out/(source.stem+'.lst')).read_bytes()).hexdigest(),'linkMap':map_evidence,
                  'cases':native_checks},
        'events':{name:events for name,(events,_) in cases.items()},'profiles':{},
    }
    for profile in ('debug','release'):
        out = WORK/profile
        # Pin the extracted fixture instead of authorizing a different HAL.
        with patch('compat.fixes.GOZ_WINDOW_HAL_SHA256',unit_hash):
            build = apc.build(source,[unit],out,profile,target=TARGET,fixes=(FIX,))
        results = {}
        for label,(events,expected) in cases.items():
            values,_ = config.observe(out,ABSTRACT_DEVICE,events,image_name=source.stem,result_count=2)
            assert values == expected, (profile,label,values)
            results[label] = values
        generated = (out/'generated/HAL_STM32F7xx.pas').read_text(encoding='ascii')
        assert generated.count('{$OPTIMIZATION NOCSE}') == 1
        assert all(f'System.LongWord absolute ${address:08X};' in generated for _,address,_ in REGISTERS)
        assert 'NOCSE' not in (out/f'generated/{source.stem}.pas').read_text(encoding='ascii')
        assembly = out/(source.stem+'.disasm.txt')
        report['profiles'][profile] = {'binSha256':build['sha256'],'cases':results,
                                       'disassemblySha256':hashlib.sha256(assembly.read_bytes()).hexdigest()}
    (ROOT/'reports/f767-dwt-sfr-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print('DWT init, reset, count and repeated read order passed in mPARM and both ARM profiles')


if __name__ == '__main__':
    main()
