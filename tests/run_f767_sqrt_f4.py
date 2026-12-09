"""Compare binary32 results and FPSCR of the pinned HAL SQRT_F4."""

import argparse
import hashlib
import itertools
import json
from pathlib import Path
import random
from unittest.mock import patch

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_FPSCR, UC_ARM_REG_LR, UC_ARM_REG_PC,
                               UC_ARM_REG_R0, UC_ARM_REG_S0, UC_ARM_REG_SP)

import apc
import compare_targets as legacy
import run_record_layout as layout
import run_record_strings as native_execution
from compare_goz_f401_adxl_native import native_clock_model
from compat.fixes import GOZ_WINDOW_HAL_SHA256
from compat.project import read_source
from compat.sqrt_f4_f767 import FIX
from compat.targets import TARGETS
from emulator_version import engine_info
from run_goz_f401_full import adxl


ROOT = Path(__file__).resolve().parents[1]
HAL = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet/HAL_STM32F7xx.mpas'
WORK = ROOT/'build/f767-hal-sqrt'
CORE = TARGETS['STM32F767ZI']
MARKER = 0x600D002D
HEADER = 'Function SQRT_F4(f_in : real) : real;'
PROBE = """program SqrtF4Probe;
uses HAL_STM32F7xx;
var Results:array[0..1] of DWord; InputReal, OutputReal:Real;
begin
  InputReal:=4.0;
  OutputReal:=SQRT_F4(InputReal);
  if OutputReal=2.0 then Results[0]:=42;
  Results[1]:=$600D002D;
  while true do;
end.
"""
EDGE_BITS = (0,0x80000000,1,0x80000001,0x007fffff,0x807fffff,
             0x00800000,0x80800000,0x3f800000,0x3fffffff,0x40000000,
             0x40000001,0x40800000,0x7f7fffff,0xff7fffff,0xbf800000,
             0x7f800000,0xff800000,0x7fc00000,0x7fc12345,0xffc12345,
             0x7f800001,0x7fa12345,0xffa12345)
MODE_BITS = tuple((dn<<25)|(fz<<24)|(rounding<<22)
                  for dn,fz,rounding in itertools.product(range(2),range(2),range(4)))
PRESET_BITS = (0,0xA000009E)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path,source):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(source.replace('\r\n','\n').replace('\n','\r\n').encode('ascii'))
    return path


def adapter():
    assert sha(HAL) == GOZ_WINDOW_HAL_SHA256
    original = read_source(HAL)[0]
    first = original.index(HEADER)
    stop = original.index('\r\nend;',first)+len('\r\nend;')
    return 'unit HAL_STM32F7xx;\r\n'+HEADER+'\r\nimplementation\r\n'+original[first:stop]+'\r\nend.\r\n'


def observe(image,flash,stop,entry,*,native=False):
    options = {'prepare_mmio':native_clock_model} if native else {}
    cpu,_ = adxl.prepare_image(image,CORE,flash_base=flash,stop_before=stop,**options)
    stub = 0x30000000
    cpu.mem_map(stub,0x1000)
    cpu.mem_write(stub,bytes.fromhex('e1ee100a7047'))  # vmsr FPSCR,r0; bx lr
    expected_sp = cpu.reg_read(UC_ARM_REG_SP)
    path = []

    def trace(uc,address,sz,_user):
        path.append((address-entry,sz))

    def call(address):
        cpu.reg_write(UC_ARM_REG_LR,stop|1)
        cpu.emu_start(address|1,0,count=64)
        assert cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == expected_sp

    rng = random.Random(767)
    inputs = (*EDGE_BITS,*(rng.getrandbits(32) for _ in range(32)))
    cases = {}
    argument = UC_ARM_REG_S0 if native else UC_ARM_REG_R0
    other = UC_ARM_REG_R0 if native else UC_ARM_REG_S0
    for mode,preset,bits in itertools.product(MODE_BITS,PRESET_BITS,inputs):
        cpu.reg_write(UC_ARM_REG_R0,mode|preset)
        call(stub)
        assert cpu.reg_read(UC_ARM_REG_FPSCR) == mode|preset
        cpu.reg_write(argument,bits)
        cpu.reg_write(other,0x41800000)
        hook = cpu.hook_add(UC_HOOK_CODE,trace,begin=entry,end=entry+48) if not cases else None
        call(entry)
        if hook is not None:
            cpu.hook_del(hook)
        cases[f'{mode|preset:08x}:{bits:08x}'] = (cpu.reg_read(argument),cpu.reg_read(UC_ARM_REG_FPSCR))
    assert cases['00000000:40800000'] == (0x40000000,0)
    assert cases['00000000:80000000'] == (0x80000000,0)
    assert cases['00000000:7fa12345'] == (0x7fe12345,1)
    assert cases['02000000:7fa12345'] == (0x7fc00000,0x02000001)
    assert cases['01000000:80000001'] == (0x80000000,0x01000080)
    assert cases['00000000:40000000'] == (0x3fb504f3,0x10)
    assert cases['00400000:40000000'] == (0x3fb504f4,0x00400010)
    assert cases['03400000:40000000'] == (0x3fb504f4,0x03400010)
    byte_count = sum(sz for _,sz in path)
    assert path[-1][0]+path[-1][1] == byte_count
    return cases,image[entry-flash:entry-flash+byte_count].hex()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-only',action='store_true')
    args = parser.parse_args()
    project = write(WORK/'inputs/SqrtF4Probe.mpas',PROBE)
    unit = write(project.with_name('HAL_STM32F7xx.mpas'),adapter())
    legacy.WORK = WORK/'native'
    compiler = legacy.prepare_native(CORE)
    out,built = legacy.build_native(compiler,CORE,project,[unit],options=('-SSA','-O11111114'))
    name = project.stem
    image = (out/(name+'.bin')).read_bytes()
    symbols = {row['name'].lower():row['address'] for row in built['symbols']}
    assert native_execution.native_values(out,built,CORE,compiler,name,1,MARKER)==[42]
    flash = legacy.machine(CORE,compiler)['flashBase']
    cases,machine = observe(image,flash,symbols['_main'],symbols['_sqrt_f4'],native=True)
    report = {'target':CORE.name,'halSourceSha256':GOZ_WINDOW_HAL_SHA256,
              'fixtureSha256':sha(unit),'hardwareTested':False,'emulator':engine_info(),
              'native':{'binSha256':built['sha256'],'compilerSha256':built['inputHashes']['mPARM.exe'],
                        'listingSha256':sha(out/(name+'.lst')),'thumbBytes':machine},
              'expectedCasesSha256':hashlib.sha256(json.dumps(cases).encode()).hexdigest(),
              'caseCount':len(cases),'profiles':{}}
    print(len(cases),'native SQRT_F4 binary32/FPSCR cases and Pascal caller passed',machine)
    if args.native_only:
        return

    with patch('compat.fixes.GOZ_WINDOW_HAL_SHA256',sha(unit)):
        for profile in ('debug','release'):
            out = WORK/profile
            built = apc.build(project,[unit],out,profile,target=CORE.name,fixes=(FIX,))
            image = (out/(name+'.bin')).read_bytes()
            symbols = {parts[2]:int(parts[0],16) for line in (out/(name+'.symbols.txt')).read_text().splitlines()
                       if len(parts:=line.split()) == 3}
            entry = symbols['HAL_STM32F7XX_$$_SQRT_F4$SINGLE$$SINGLE']
            observed,machine = observe(image,CORE.flash_base,symbols['PASCALMAIN'],entry)
            for case,expected in cases.items():
                assert observed[case] == expected,(profile,case,observed[case],expected)
            assert machine.count('b1eec00a') == 1,machine
            values,_ = layout.observe(out,name,1,MARKER,CORE)
            assert values == [42],(profile,values)
            report['profiles'][profile] = {'binSha256':built['sha256'],'thumbBytes':machine,
                                         'disassemblySha256':sha(out/(name+'.disasm.txt'))}
        try:
            apc.build(project,[unit],WORK/'soft','release',target=CORE.name,fixes=(FIX,),fpu='soft')
        except ValueError as exc:
            assert f'FIX001: {FIX} requires the hardware FPU' in str(exc),exc
            report['explicitSoftDiagnostic'] = str(exc)
        else:
            raise AssertionError('Explicit soft unexpectedly accepted SQRT_F4')
    (ROOT/'reports/f767-hal-sqrt-f4-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(len(cases),'equal binary32 results and FPSCR states per ARM profile')


if __name__ == '__main__':
    main()
