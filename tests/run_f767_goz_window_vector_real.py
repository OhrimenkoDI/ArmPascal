"""Compare GOZ-Window CosSin and its Newton sqrt to F767 mPARM code."""

import hashlib
import itertools
import json
import random
import re
import struct
from unittest.mock import patch

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import (UC_ARM_REG_FPSCR, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4,
                               UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_S0, UC_ARM_REG_S1,
                               UC_ARM_REG_S2, UC_ARM_REG_S3, UC_ARM_REG_S16, UC_ARM_REG_S17,
                               UC_ARM_REG_S18, UC_ARM_REG_S19, UC_ARM_REG_SP)

import apc
import audit_f767_legacy_double as native
import compare_targets as legacy
import run_record_layout as layout
from compat.goz_window_vector_real import FIX
from emulator_version import engine_info
from run_goz_f401_full import adxl


ROOT = native.ROOT
CORE = native.CORE
WORK = ROOT/'build/f767-vector-real'
RUNTIME = ROOT/'compat/runtime/APCGozWindowReal.pas'
MARKER = 0x600D0032
SETTINGS = tuple((dn<<25)|(fz<<24)|(rounding<<22)|preset
                 for dn,fz,rounding,preset in itertools.product(range(2),range(2),range(4),(0,0xA000009E)))
PROBE = """program VectorRealProbe;
uses uLibProc;
var Results:array[0..3] of DWord; CosValue,SinValue:Real;
begin
  CosSinBetween2Vectors(1.0,0.0,0.0,1.0,CosValue,SinValue);
  if (CosValue=0.0) and (SinValue=1.0) then Results[0]:=44;
  CosSinBetween2Vectors(1.0,0.0,0.0,-1.0,CosValue,SinValue);
  if (CosValue=0.0) and (SinValue=-1.0) then Results[1]:=45;
  CosSinBetween2Vectors(0.0,0.0,1.0,0.0,CosValue,SinValue);
  if (CosValue=1.0) and (SinValue=0.0) then Results[2]:=46;
  Results[3]:=$600D0032;
  while true do;
end.
"""


def binary32(value):
    return struct.unpack('<I',struct.pack('<f',value))[0]


def vector_inputs():
    fixed = ((1,0,0,1),(1,0,0,-1),(0,0,1,0),(1,2,3,4),(1,2,3,-4),(3,4,3,4),(0.5,0.25,0.125,-0.75),
             (1,1,-1,-1),(0.125,-0.25,0.5,0.75),(-0.0,0.0,-0.0,1),(1e20,-1e20,1,-1))
    rng = random.Random(76763)
    generated = (tuple(rng.uniform(-1e8,1e8) for _ in range(4)) for _ in range(12))
    ordinary = [tuple(map(binary32,values)) for values in itertools.chain(fixed,generated)]
    special = [(0x7f800000,0,0,0x3f800000),(0xff800000,0,0x3f800000,0),
               (0x7fc12345,0x3f800000,0x3f800000,0),(0x7fa12345,0x3f800000,0x3f800000,0),
               (1,0x00800000,0x3f800000,1),(0x7f7fffff,0x3f800000,0x40000000,0x3f800000)]
    return (*ordinary,*special)


def collect(image,flash,main,root,vector,sqrt_inputs,*,mparm=False):
    cpu,_ = adxl.prepare_image(image,CORE,flash_base=flash,stop_before=main)
    scratch = 0x30000000
    cpu.mem_map(scratch,0x1000)
    cpu.mem_write(scratch,bytes.fromhex('e1ee100a7047'))  # vmsr FPSCR,r0; bx lr
    cpu.reg_write(UC_ARM_REG_SP,cpu.reg_read(UC_ARM_REG_SP)-8)
    sp = cpu.reg_read(UC_ARM_REG_SP)
    output = scratch+0x100
    values = []
    observed_vars = []

    def var_access(current,access,address,width,value,_user):
        assert width == 4
        if access == UC_MEM_READ:
            value = struct.unpack('<I',current.mem_read(address,4))[0]
        observed_vars.append(('read' if access == UC_MEM_READ else 'write',address-output,value&0xffffffff))

    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,var_access,begin=output,end=output+7)

    def call(address):
        cpu.reg_write(UC_ARM_REG_LR,main|1)
        cpu.emu_start(address|1,0,count=2000)
        assert cpu.reg_read(UC_ARM_REG_PC) == main and cpu.reg_read(UC_ARM_REG_SP) == sp

    def set_fpscr(setting):
        cpu.reg_write(UC_ARM_REG_R0,setting)
        call(scratch)
        assert cpu.reg_read(UC_ARM_REG_FPSCR) == setting

    root_result = UC_ARM_REG_S0 if mparm else UC_ARM_REG_R0
    for setting,bits in itertools.product(SETTINGS,sqrt_inputs):
        set_fpscr(setting)
        cpu.reg_write(root_result,bits)
        call(root)
        values.append((setting,bits,cpu.reg_read(root_result),cpu.reg_read(UC_ARM_REG_FPSCR)))

    vectors = []
    saved = (UC_ARM_REG_R4,UC_ARM_REG_R5,UC_ARM_REG_R6,UC_ARM_REG_S16,UC_ARM_REG_S17,
             UC_ARM_REG_S18,UC_ARM_REG_S19)
    for setting,inputs,aliased in itertools.product(SETTINGS,vector_inputs(),(False,True)):
        cpu.mem_write(output,bytes.fromhex('A5A5A5A55A5A5A5A'))
        points = output,output if aliased else output+4
        set_fpscr(setting)
        if mparm:
            for register,value in zip((UC_ARM_REG_S0,UC_ARM_REG_S1,UC_ARM_REG_S2,UC_ARM_REG_S3),inputs):
                cpu.reg_write(register,value)
            cpu.reg_write(UC_ARM_REG_R0,points[0])
            cpu.reg_write(UC_ARM_REG_R1,points[1])
        else:
            for register,value in zip((UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3),inputs):
                cpu.reg_write(register,value)
            cpu.mem_write(sp,struct.pack('<II',*points))
            for i,register in enumerate(saved):
                cpu.reg_write(register,0xa5a50001+i)
        observed_vars.clear()
        call(vector)
        if not mparm:
            assert [cpu.reg_read(register) for register in saved] == [0xa5a50001+i for i in range(len(saved))]
        words = struct.unpack('<II',cpu.mem_read(output,8))
        assert not aliased or words[1] == 0x5a5a5a5a
        vectors.append((setting,inputs,aliased,words,cpu.reg_read(UC_ARM_REG_FPSCR),tuple(observed_vars)))
    return values,vectors


def main():
    native.main()
    reference = json.loads((native.WORK/'native.json').read_text(encoding='utf-8'))
    sqrt_inputs = sorted({int(row['input'],16) for row in reference['trigonSqrtVsVSQRT']}|{0x7fa12345,0xffa12345})
    native_out = native.WORK/'native'/CORE.name/'mikroPascal'
    listing = native_out/'DoubleAliasProbe.lst'
    symbols = {name.lower():int(value,16) for value,name in re.findall(
        r'(?m)^0x([\dA-Fa-f]+)\s+\[\d+\]\s+(\S+)',listing.read_text(encoding='cp1251'))}
    flash = legacy.machine(CORE,native.WORK/'native/compiler')['flashBase']
    oracle = collect((native_out/'DoubleAliasProbe.bin').read_bytes(),flash,symbols['_main'],
                     symbols['_sqrt'],symbols['_cossinbetween2vectors'],sqrt_inputs,mparm=True)
    root_cases,vector_cases = oracle
    unordered = next(row for row in vector_cases if row[4]&0xf0000000==0x30000000 and not row[2])
    assert len(unordered[5]) == 5 and unordered[5][-1][0] == 'write',unordered
    aliased = next(row for row in vector_cases if row[2] and len(row[5]) == 5)

    source = native.write(WORK/'inputs/VectorRealProbe.mpas',PROBE)
    unit = native.write(source.with_name('uLibProc.mpas'),native.adapter())
    report = {'target':CORE.name,'hardwareTested':False,'emulator':engine_info(),'runtimeSha256':native.sha(RUNTIME),
              'ownerSha256':native.OWNER_SHA,'fixtureSha256':native.sha(unit),'probeSha256':native.sha(source),
              'nativeBinSha256':reference['binSha256'],'nativeListingSha256':reference['listingSha256'],
              'sqrtCases':len(root_cases),'vectorCases':len(vector_cases),
              'traceSha256':hashlib.sha256(json.dumps(oracle).encode()).hexdigest(),
              'vectorTraceExamples':{'unordered':unordered,'alias':aliased},'profiles':{}}
    name = source.stem
    for profile in ('debug','release'):
        out = WORK/profile
        with patch('compat.goz_window_vector_real.SOURCE_SHA',native.sha(unit)):
            apc.build(source,[unit],out,profile,target=CORE.name,fixes=(FIX,))
        symbols = {fields[2]:int(fields[0],16) for line in (out/(name+'.symbols.txt')).read_text().splitlines()
                   if len(fields:=line.split()) == 3}
        vector, = (value for label,value in symbols.items() if label.startswith('ULIBPROC_$$_COSSINBETWEEN2VECTORS$'))
        root = symbols['APCGOZWINDOWREAL_$$_LEGACYVECTORSQRT$SINGLE$$SINGLE']
        image = out/(name+'.bin')
        observed = collect(image.read_bytes(),CORE.flash_base,symbols['PASCALMAIN'],root,vector,sqrt_inputs)
        for expected_rows,actual_rows in zip(oracle,observed):
            for expected,actual in zip(expected_rows,actual_rows,strict=True):
                assert expected == actual,(profile,expected,actual)
        assert layout.observe(out,name,3,MARKER,CORE)[0] == [44,45,46]
        report['profiles'][profile] = {'binSha256':native.sha(image),'disassemblySha256':native.sha(out/(name+'.disasm.txt'))}
        print(profile,len(root_cases),'sqrt cases and',len(vector_cases),'vector traces match')
    (ROOT/'reports/f767-goz-window-vector-real-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
