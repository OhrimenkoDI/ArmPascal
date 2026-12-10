"""Replay GOZ-Window's native ArcTan2 entry in Cortex-M7."""
import argparse
import itertools
import json
import math
from pathlib import Path
import struct

from unicorn import UC_HOOK_MEM_READ, UC_MEM_READ
from unicorn.arm_const import (UC_ARM_REG_FPSCR, UC_ARM_REG_LR, UC_ARM_REG_PC,
                               UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_S0, UC_ARM_REG_SP)
import apc
import compare_targets as legacy
from compat.corpus import sha, verify_snapshot
from compat.goz_window_legacy_math import ANGLE_FIX, POSITION_FIX
from compat.project import read_source
from run_record_layout import execute_target
from run_record_strings import native_values
from compat.targets import get_target
from run_f767_goz_window_vector_real import binary32, SETTINGS
from run_goz_f401_full import adxl
from run_goz_window_move_audit import IMAGE_SHA256

ROOT = apc.ROOT
WORK = ROOT/'build/f767-window-atan2'
CORE = get_target('STM32F767ZI')
NATIVE_MAIN = 0x08008CD4
NATIVE_WRAPPER = 0x08007E28

def inputs():
    normal = [(dy,dx) for dy,dx in itertools.product((0.125,0.5,1.0,2.0,-0.125,-0.5,-1.0,-2.0),repeat=2)]
    normal.extend(itertools.product((0.0,-0.0,1.0,-1.0),repeat=2))
    special = (0x00000001,0x80000001,0x00800000,0x80800000,0x7f7fffff,
               0x7f800000,0xff800000,0x7fc12345,0x7fa12345,0xffc12345)
    ordinary = [(binary32(a),binary32(b)) for a,b in normal]
    extreme = [(a,b) for a,b in itertools.product(special,(0x00000000,0x3f800000,0xbf800000,*special))]
    return tuple(dict.fromkeys((*ordinary,*extreme,*(tuple(reversed(pair)) for pair in extreme))))

def collect(image, main, routine, *, native=False, core=CORE):
    cpu,_ = adxl.prepare_image(image,core,flash_base=core.flash_base,stop_before=main)
    scratch=0x30000000
    cpu.mem_map(scratch,0x1000)
    cpu.mem_write(scratch,bytes.fromhex('e1ee100a7047'))
    sp=cpu.reg_read(UC_ARM_REG_SP)
    dy,dx=scratch+0x100,scratch+0x104
    trace=[]
    def read(_uc,access,address,width,_value,_user):
        assert access==UC_MEM_READ and width==4
        trace.append(address-dy)
    cpu.hook_add(UC_HOOK_MEM_READ,read,begin=dy,end=dx+3)
    def call(address):
        cpu.reg_write(UC_ARM_REG_LR,main|1)
        cpu.emu_start(address|1,0,count=2000)
        assert cpu.reg_read(UC_ARM_REG_PC)==main and cpu.reg_read(UC_ARM_REG_SP)==sp
    rows=[]
    for setting,(a,b) in itertools.product(SETTINGS,inputs()):
        cpu.reg_write(UC_ARM_REG_R0,setting)
        call(scratch)
        assert cpu.reg_read(UC_ARM_REG_FPSCR)==setting
        cpu.mem_write(dy,struct.pack('<II',a,b))
        cpu.reg_write(UC_ARM_REG_R0,dy)
        cpu.reg_write(UC_ARM_REG_R1,dx)
        trace.clear()
        call(routine)
        result=cpu.reg_read(UC_ARM_REG_S0 if native else UC_ARM_REG_R0)
        rows.append((setting,a,b,result,cpu.reg_read(UC_ARM_REG_FPSCR),tuple(trace)))
    return rows

def f32(bits):
    return struct.unpack('<f',struct.pack('<I',bits))[0]

def native_angles(image):
    observations=collect(image,NATIVE_MAIN,NATIVE_WRAPPER,native=True)
    assert all(row[-1]==(4,0) for row in observations)
    normalized=[row for row in observations if row[0]==0]
    zero=[row for row in normalized if row[1] in (0,0x80000000) and row[2] in (0,0x80000000)]
    assert len(zero)==4 and all(math.isnan(f32(row[3])) for row in zero)
    ordinary=[row for row in normalized if all(math.isfinite(f32(bits)) and 0.125<=abs(f32(bits))<=2.0 for bits in row[1:3])]
    errors=[abs(f32(r[3])-math.atan2(f32(r[1]),f32(r[2]))) for r in ordinary]
    assert len(ordinary)==64 and max(errors)<1e-6
    return observations, max(errors), zero


MARKER = 0x600D0070
PROJECT = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window'
UNIT = PROJECT/'Libs/uLibProc.mpas'
POSITION_RESULTS = [1,2,0xffffffff,3,4,0,0xffffffff,7]
POSITION_PROBE = """program PositionProbe;
uses uLibProc;
var Sample: string[8]; Results: array[0..8] of DWord;
begin
  Sample := 'ABBA';
  Results[0] := DWord(Position(Chr(66),Sample,0,4));
  Results[1] := DWord(Position(Chr(66),Sample,2,4));
  Results[2] := DWord(Position(Chr(65),Sample,1,3));
  Results[3] := DWord(Position(Chr(65),Sample,3,4));
  Results[4] := DWord(Position(Chr(0),Sample,4,5));
  Sample[0] := #255;
  Results[5] := DWord(Position(Chr(255),Sample,0,4));
  Results[6] := DWord(Position(Chr(65),Sample,4,4));
  Sample[7] := #128;
  Results[7] := DWord(Position(Chr(128),Sample,7,8));
  Results[8] := $600D0070;
  while true do;
end.
"""


def write(path,source):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(source.replace('\r\n','\n').replace('\n','\r\n').encode('cp1251'))
    return path


def native_position():
    source = write(WORK/'native-input/PositionProbe.mpas',POSITION_PROBE)
    original = read_source(UNIT)[0]
    start = original.index('Function Position',original.index('implementation'))
    stop = original.index('Function LdHexToByte',start)
    signature = original[start:original.index('\r\n',start)]
    position = write(WORK/'native-input/uLibProc.mpas',
                     'unit uLibProc;\n'+signature+'\nimplementation\n'+original[start:stop]+'end.\n')
    legacy.WORK = WORK/'native-position'
    compiler = legacy.prepare_native(CORE)
    out,built = legacy.build_native(compiler,CORE,source,[position],options=('-SSA','-O11111114'),
                                    libraries=('__Lib_String.emcl',))
    result = native_values(out,built,CORE,compiler,source.stem,len(POSITION_RESULTS),MARKER)
    assert result==POSITION_RESULTS,(result,POSITION_RESULTS)
    listing=out/(source.stem+'.lst')
    code=listing.read_text(encoding='cp1251')
    start=code.index('_Position:')
    section=code[start:code.index('; end of _Position',start)]
    assert 'LDRB' in section and 'CMP' in section
    return {'values':result,'binSha256':sha(out/(source.stem+'.bin')),'listingSha256':sha(listing)}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('native_bin',type=Path)
    args=parser.parse_args()
    assert sha(args.native_bin)==IMAGE_SHA256
    before=verify_snapshot(PROJECT)
    observations,error,zero_cases=native_angles(args.native_bin.read_bytes())
    original_position=native_position()
    program=POSITION_PROBE.replace('program PositionProbe;','program GozWindowMathProbe;')
    program=program.replace('begin\n',"Dy, Dx, Computed: Real;\nbegin\n  Dy := 1.0; Dx := 0.0;\n  Computed := ArcTan2(Dy,Dx);\n",1)
    source=write(WORK/'GozWindowMathProbe.mpas',program)
    fixes=('goz-window-strtofloat','goz-window-vector-real',ANGLE_FIX,POSITION_FIX)
    report={'target':CORE.name,'hardwareTested':False,'nativeSha256':IMAGE_SHA256,
            'observations':len(observations),'inputPairs':len(inputs()),'fpscrSettings':len(SETTINGS),
            'worstErrorRadiansInOrdinaryCases':error,'zeroVectorCases':zero_cases,'position':original_position,
            'nativeTraceSha256':sha_records(observations),'profiles':{}}
    for profile in ('debug','release'):
        out=WORK/profile
        built=apc.build(source,[UNIT],out,profile,target=CORE.name,fixes=fixes)
        name=source.stem
        symbols={p[2]:int(p[0],16) for line in (out/(name+'.symbols.txt')).read_text().splitlines()
                 if len(p:=line.split())==3}
        angle,=(v for k,v in symbols.items() if k.startswith('ULIBPROC_$$_ARCTAN2$'))
        actual=collect((out/(name+'.bin')).read_bytes(),symbols['PASCALMAIN'],angle)
        assert len(actual)==len(observations)
        assert all(got==want for got,want in zip(actual,observations)), next(
            ((got,want) for got,want in zip(actual,observations) if got!=want),None)
        values,_=execute_target(out,name,len(POSITION_RESULTS),MARKER,CORE)
        assert values==original_position['values'],values
        report['profiles'][profile]={'angleCases':len(actual),'angleTraceSha256':sha_records(actual),
                                     'positionValues':values,'binSha256':built['sha256'],
                                     'disasmSha256':sha(out/(name+'.disasm.txt'))}
        print(profile,len(actual),'atan2 cases and',len(values),'Position values',flush=True)
    assert verify_snapshot(PROJECT)==before
    (WORK/'machine.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


def sha_records(records):
    import hashlib
    return hashlib.sha256(json.dumps(records).encode()).hexdigest()


if __name__=='__main__':
    main()
