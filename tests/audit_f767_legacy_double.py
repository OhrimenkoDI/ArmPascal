"""Measure mPARM Double storage and the pinned GOZ-Window cosine/sine routine."""

import hashlib
import json
from pathlib import Path
import random
import re

from unicorn.arm_const import (UC_ARM_REG_FPSCR, UC_ARM_REG_LR, UC_ARM_REG_PC,
                               UC_ARM_REG_R0, UC_ARM_REG_S0, UC_ARM_REG_SP)

import compare_targets as legacy
from compat.project import read_source
from compat.targets import TARGETS
from emulator_version import engine_info
from run_goz_f401_full import adxl
from run_record_strings import native_values


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT/'build/f767-legacy-double'
OWNER = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Libs/uLibProc.mpas'
OWNER_SHA = '12e3efdb4fcb2dc3538d3da018d65c486f51962e56acf8bc79d31020ab927169'
CORE = TARGETS['STM32F767ZI']
MARKER = 0x600D0031
HEADER = 'Procedure CosSinBetween2Vectors(Lx,Ly,Sx,Sy:Double; var CosFi,SinFi : Double);'
PROBE = """program DoubleAliasProbe;
uses uLibProc;
var Results:array[0..8] of DWord;
    LargeDouble, CosValue, SinValue:Double;
    LargeExtended:Extended;
    ValueReal:Real;

procedure IncrementValues;
begin
  LargeDouble:=LargeDouble+1.0;
  LargeExtended:=LargeExtended+1.0;
end;

begin
  Results[0]:=SizeOf(LargeDouble);
  Results[1]:=SizeOf(LargeExtended);
  Results[2]:=SizeOf(ValueReal);
  LargeDouble:=16777216.0;
  LargeExtended:=16777216.0;
  IncrementValues;
  if LargeDouble=16777216.0 then Results[3]:=42;
  if LargeExtended-16777216.0=1.0 then Results[4]:=43;
  CosSinBetween2Vectors(1.0,0.0,0.0,1.0,CosValue,SinValue);
  if (CosValue=0.0) and (SinValue=1.0) then Results[5]:=44;
  CosSinBetween2Vectors(1.0,0.0,0.0,-1.0,CosValue,SinValue);
  if (CosValue=0.0) and (SinValue=-1.0) then Results[6]:=45;
  CosSinBetween2Vectors(0.0,0.0,1.0,0.0,CosValue,SinValue);
  if (CosValue=1.0) and (SinValue=0.0) then Results[7]:=46;
  Results[8]:=$600D0031;
  while true do;
end.
"""


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path,source):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(source.replace('\r\n','\n').replace('\n','\r\n').encode('cp1251'))
    return path


def adapter():
    assert sha(OWNER) == OWNER_SHA
    original = read_source(OWNER)[0]
    start = original.index(HEADER,original.index('implementation'))
    end = original.index('Function ArcTan2',start)
    return 'unit uLibProc;\n'+HEADER+'\nimplementation\n'+original[start:end]+'end.\n'


def compare_sqrt(image,flash,main,library):
    cpu,_ = adxl.prepare_image(image,CORE,flash_base=flash,stop_before=main)
    stub = 0x30000000
    cpu.mem_map(stub,0x1000)
    cpu.mem_write(stub,bytes.fromhex('e1ee100a7047'))  # vmsr FPSCR,r0; bx lr
    cpu.mem_write(stub+0x100,bytes.fromhex('b1eec00a7047'))  # vsqrt.f32 s0,s0; bx lr
    sp = cpu.reg_read(UC_ARM_REG_SP)

    def call(address):
        cpu.reg_write(UC_ARM_REG_LR,main|1)
        cpu.emu_start(address|1,0,count=2000)
        assert cpu.reg_read(UC_ARM_REG_PC) == main and cpu.reg_read(UC_ARM_REG_SP) == sp

    def root(entry,bits,rounding):
        cpu.reg_write(UC_ARM_REG_R0,rounding<<22)
        call(stub)
        cpu.reg_write(UC_ARM_REG_S0,bits)
        call(entry)
        return cpu.reg_read(UC_ARM_REG_S0),cpu.reg_read(UC_ARM_REG_FPSCR)

    edges = (0,0x80000000,1,0x00800000,0x3f800000,0x40000000,0x40400000,
             0x40800000,0xbf800000,0x7f7fffff,0x7f800000,0x7fc12345)
    rng = random.Random(76763)
    inputs = (*edges,*(rng.randrange(0x00800000,0x7f800000) for _ in range(84)))
    cases = []
    for mode in range(4):
        for bits in inputs:
            old,old_fpscr = root(library,bits,mode)
            hardware,hardware_fpscr = root(stub+0x100,bits,mode)
            cases.append({'input':f'{bits:08X}','rounding':mode,'native':f'{old:08X}',
                          'hardware':f'{hardware:08X}','nativeFPSCR':f'{old_fpscr:08X}',
                          'hardwareFPSCR':f'{hardware_fpscr:08X}'})
    assert next(row for row in cases if row['input']=='BF800000' and row['rounding']==0)['native'] == '00000000'
    return cases


def main():
    source = write(WORK/'inputs/DoubleAliasProbe.mpas',PROBE)
    unit = write(source.with_name('uLibProc.mpas'),adapter())
    legacy.WORK = WORK/'native'
    compiler = legacy.prepare_native(CORE)
    out,built = legacy.build_native(compiler,CORE,source,[unit],options=('-SSA','-O11111114'),
                                    libraries=('__Lib_Trigon.emcl',))
    name = source.stem
    values = native_values(out,built,CORE,compiler,name,8,MARKER)
    assert values == [4,8,4,42,43,44,45,46],values
    listing_path = out/(name+'.lst')
    listing = listing_path.read_text(encoding='cp1251')
    body = listing.split('_CosSinBetween2Vectors:\n',1)[1].split('; end of _CosSinBetween2Vectors',1)[0]
    operations = re.findall(r'(?m)^0x[\dA-Fa-f]+\s+0x[\dA-Fa-f]+\s+([A-Z][A-Z.\d]+)\b',body)
    assert any(op.endswith('.F32') for op in operations) and not any(op.endswith('.F64') for op in operations)
    assert len(re.findall(r'\bBL\s+_sqrt\+0\b',body)) == 3
    image = out/(name+'.bin')
    symbols = {row['name'].lower():row['address'] for row in built['symbols']}
    roots = compare_sqrt(image.read_bytes(),legacy.machine(CORE,compiler)['flashBase'],symbols['_main'],symbols['_sqrt'])
    report = {'target':CORE.name,'ownerSha256':OWNER_SHA,'probeSha256':sha(source),'fixtureSha256':sha(unit),
              'values':values,'cosSinOperations':operations,'binSha256':built['sha256'],
              'listingSha256':sha(listing_path),'hardwareTested':False,'emulator':engine_info(),
              'trigonSqrtVsVSQRT':roots}
    (WORK/'native.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print('Double/Extended/Real widths, precision and CosSin outputs:',values)
    print(sum(row['native']!=row['hardware'] for row in roots),'different bits in',len(roots),'sqrt cases')


if __name__ == '__main__':
    main()
