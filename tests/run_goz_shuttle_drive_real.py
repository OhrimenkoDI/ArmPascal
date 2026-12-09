"""Measure the linked Shuttle Real32 routine without calling the downstream drive helper."""
import argparse
import itertools
import json
import re
import struct
from unittest.mock import patch

import apc
import audit_goz_g2t_reset as fpu_reference
from audit_f767_legacy_bench_archive import ARCHIVES, LISTINGS, SNAPSHOTS, WORK as ARCHIVE_WORK
from audit_goz_window_clock import verify_binary_instructions
from compat.corpus import sha, verify_snapshot
from compat.frontend import tokenize
from compat.goz_shuttle_drive_real import HEADER, SINK, TARGET, lower, plan, source_for_target
from compat.project import build_inputs, read_source
from run_f767_goz_uart import FLASH, build_machine, read_symbols, store
from run_goz_shuttle_dtcm_profile import write_fixture
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import (UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC, UC_ARM_REG_PC,
                               UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_ARM_REG_S0, UC_ARM_REG_S1, UC_ARM_REG_S2)


SNAPSHOT = SNAPSHOTS/'GOZ-Shuttle'
LISTING = LISTINGS/'GOZ-Shuttle/G3D.lst'
REFERENCE = ARCHIVE_WORK/'GOZ-Shuttle/G3D.bin'
EXPECTED = ARCHIVES['GOZ-Shuttle']
WORK = apc.ROOT/'build/f767-shuttle-drive-real/typed-constants'
OWNER = SNAPSHOT/'Navi/uDriveFunMit.mpas'
NAME = 'DriveRealProbe'
ENTRY, SINK_ENTRY = 0x080130C4, 0x080033CC
NATIVE_COS, NATIVE_LEFT, NATIVE_RIGHT = 0x2000F08C, 0x2000BA34, 0x2000BA88
FPSCR_WORD, RESET_ENTRY, ENABLE_FPU = 0x0801FFE0,0x080197B8,0x08019CF8
ARM_ENTRY = 'UDRIVEFUNMIT_$$_SETSPEEDLRILON$SINGLE$SINGLE$SINGLE'
ARM_SINK = 'UDRIVEFUNMIT_$$_SETSPEEDLR$TSPEEDRAMPDATA$SINGLE$TSPEEDRAMPDATA$SINGLE'


def significant(source,path):
    return [t for t in tokenize(source,str(path)) if t.kind not in ('comment','space','directive')]


def scope(source):
    entry = significant(source,OWNER)
    edits,covered = lower(entry,True)
    assert len(edits)==6 and len(covered)==2
    for start,end,replacement in reversed(edits):
        source=source[:start]+replacement+source[end:]
    return source


def guards():
    raw,_ = read_source(OWNER)
    selected = plan([OWNER],[raw])

    def reject(expected,operation):
        try:
            operation()
        except ValueError as error:
            assert expected in str(error),str(error)
        else:
            raise AssertionError(expected)

    for target,fpu in (('STM32F401RC','FPV4_S16'),(TARGET,'SOFT')):
        reject('requires STM32F767ZI',lambda:source_for_target([selected],target,fpu))
    for before,after,reason in (
        ('VOmegaFi:double','VOmegaFi:Extended','exact declaration'),
        ('cTelBaseMOVE = 0.679','cTelBaseMOVE = 0.651','base constant'),
        ('SetSpeedLeft  := (vSpeedX -','SetSpeedLeft  := (vSpeedX +','formula and call order'),
        ('IntFiFin     : real','IntFiFin     : Double','Double use outside'),
    ):
        changed = raw.replace(before,after,1)
        assert changed!=raw
        reject(reason,lambda:scope(changed))
    assert lower(significant(raw,OWNER),False)==([],set())
    return 6


def inventory():
    assert sha(REFERENCE)==EXPECTED['bin'] and sha(LISTING)==EXPECTED['lst']
    paths,_,_,_ = build_inputs(SNAPSHOT/'G3D.mppar')
    doubles = {}
    for path in paths:
        source,_ = read_source(path)
        matches = [(token.line,token.column) for token in significant(source,path)
                   if token.kind=='id' and token.text.casefold()=='double']
        if matches:
            doubles[path.relative_to(SNAPSHOT).as_posix()] = matches
    assert {path:len(sites) for path,sites in doubles.items()}=={
        'Navi/uDriveFunMit.mpas':2,'Libs/uLibProc.mpas':4}
    native = LISTING.read_text(encoding='cp1251')
    ordinary = re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)[ \t]+(\S[^\r\n]*)',native,re.M)
    rows = {int(address,16):(opcode,operand) for address,opcode,operand in ordinary}
    binary = REFERENCE.read_bytes()
    literal_addresses = (0x08013130,0x08013134,0x08013138,0x0801313C)
    assert tuple(struct.unpack_from('<I',binary,addr-FLASH)[0] for addr in literal_addresses)==(
        0x3F2DD2F2,NATIVE_COS,NATIVE_RIGHT,NATIVE_LEFT)
    expected = {
        ENTRY+6:'VMOV.F32\tS4, S0',0x080130D4:'VMUL.F32\tS3, S0, S2',
        0x080130E6:'VDIV.F32\tS0, S1, S0',0x080130EA:'VSUB.F32\tS1, S4, S0',
        0x08013106:'VDIV.F32\tS0, S1, S0',0x0801310A:'VADD.F32\tS1, S4, S0',
        0x08013124:'BL\t_SetSpeedLR+0',0x08019D20:'ORR\tR0, R0, #12582912',
        0x08019D24:'VMSR\tFPSCR, R0',
        0x08012C72:'VSTR.32\tS0, [R4, #0]',0x08012C8A:'VSTR.32\tS0, [R3, #0]',
    }
    for call in (0x08019BA2,0x08019C00,0x08019C4A,0x08019C9E):
        expected[call] = 'BL\t_SetSpeedLRIlon+0'
        expected[call-4] = 'VLDR.32\tS0, [SP, #0]'
    for parameter in ('VSpeedX','VSpeedY','VOmegaFi'):
        assert re.search(r'\[4\]\s+FARG_SetSpeedLRIlon_'+parameter+r'\b',native)
    for parameter in ('Lx','Ly','Sx','Sy'):
        assert re.search(r'\[4\]\s+FARG_CosSinBetween2Vectors_'+parameter+r'\b',native)
    assert re.search(rf'^0x{SINK_ENTRY:X}\s+\[\d+\]\s+_SetSpeedLR$',native,re.M)
    verify_binary_instructions(binary,rows,expected)
    assert struct.unpack_from('<I',binary,4)[0]==RESET_ENTRY|1
    assert fpu_reference.bl_target(binary,RESET_ENTRY+6)==ENABLE_FPU
    for address in range(0x08019D0A,0x08019D1C,2):
        verify_binary_instructions(binary,rows,{address:'NOP'})
    with patch.object(fpu_reference,'ENABLE_FPU',ENABLE_FPU):
        cpacr_trace,fpscr = fpu_reference.enable_fpu(binary)
    return doubles,binary,{'enableFpu':f'0x{ENABLE_FPU:08X}','resetCall':f'0x{RESET_ENTRY+6:08X}',
                           'initialSp':f'0x{fpu_reference.INITIAL_SP:08X}',
                           'cpacr':cpacr_trace, 'fpscr':fpscr,'nopCount':9}


def fixture():
    raw,_ = read_source(OWNER)
    selected = plan([OWNER],[raw])
    assert source_for_target([selected],TARGET,'VFPV3_D16')==str(OWNER)
    transformed = scope(raw)
    tokens = significant(transformed,OWNER)
    keys = [t.text.casefold() for t in tokens]
    signature = ['real' if key=='double' else key for key in HEADER]
    starts = [i-1 for i,key in enumerate(keys) if key=='setspeedlrilon' and keys[i-1]=='procedure']
    end = keys.index('end',starts[1]+len(signature))
    implementation = ' '.join(t.text for t in tokens[starts[1]:end+2])
    callable_header = ' '.join(signature)
    sink = ' '.join(SINK)
    unit = f'''unit uDriveFunMit;
interface
type TAngle = record CosAng:Real; end;
     TMainShadow = record DirectionMotion:TAngle; end;
     tspeedRampData = record LastValue:Real; end;
var MainVar:TMainShadow;
    srdL,srdR:tspeedRampData;
const cTelBaseMOVE = 0.679;
{callable_header}
{sink}
implementation
{sink}
begin Lsrd.LastValue:=vspeedL; Rsrd.LastValue:=vspeedR; end;
{implementation}
end.
'''
    inputs = WORK/'fixtures'
    inputs.mkdir(parents=True,exist_ok=True)
    entry,owner = inputs/f'{NAME}.mpas',inputs/'uDriveFunMit.mpas'
    write_fixture(owner,unit)
    write_fixture(entry,f'''program {NAME};
uses uDriveFunMit;
begin
  SetSpeedLRIlon(0.0,0.0,0.0);
  while true do;
end.
''')
    return entry,owner


def f32(value):
    return struct.unpack('<I',struct.pack('<f',value))[0]


def float_value(bits):
    return struct.unpack('<f',struct.pack('<I',bits))[0]


def nearest(values):
    def round_single(value):
        return float_value(f32(value))

    x,_,omega,cosine = map(float_value,values)
    scaled = round_single(float_value(0x3F2DD2F2)*omega)
    delta = round_single(round_single(scaled*cosine)/2)
    return tuple(f32(round_single(x+term)*cosine) for term in (-delta,delta))


def cases():
    x = (0.0,-0.0,0.0625,-0.125,1.25,-2.5)
    omega = (-3.0,0.0,0.125,12.0)
    cos = (-1.0,-0.75,0.0,0.25,1.0)
    normal = [(f32(a),f32(y),f32(b),f32(c))
              for a,b,c,y in itertools.product(x,omega,cos,(0.0,-32.25))]
    edges = [tuple(map(f32,row)) for row in (
        (2.0**-149,17.0,2.0**-149,0.25),(-2.0**-149,-1.0,-2.0**-148,-0.75),
        (2.0**-126,0.0,2.0**-125,0.25),(-2.0**-125,0.0,2.0**-127,0.5),
        (2.0**-121,0.0,2.0**-148,-1.0),(2.0**-149,0.0,2.0**-128,-0.75),
        (2.0**126,0.0,2.0**125,1.0),(-2.0**126,0.0,2.0**125,-0.75),
    )]
    return normal+edges


def check(image,symbols,values,rounding):
    if symbols is None:
        entry,sink,cos,left,right = ENTRY,SINK_ENTRY,NATIVE_COS,NATIVE_LEFT,NATIVE_RIGHT
        input_regs = UC_ARM_REG_S0,UC_ARM_REG_S1,UC_ARM_REG_S2
        call_regs = UC_ARM_REG_R0,UC_ARM_REG_S0,UC_ARM_REG_R1,UC_ARM_REG_S1
    else:
        entry,sink = symbols[ARM_ENTRY],symbols[ARM_SINK]
        cos,left,right = (symbols[f'U_$UDRIVEFUNMIT_$$_{name}'] for name in ('MAINVAR','SRDL','SRDR'))
        input_regs = UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2
        call_regs = UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3
    cpu = build_machine(image)
    cpu.reg_write(UC_ARM_REG_C1_C0_2,0xF00000)
    cpu.reg_write(UC_ARM_REG_FPEXC,1<<30)
    cpu.mem_write(FPSCR_WORD,bytes.fromhex('e1 ee 10 0a'))
    cpu.reg_write(UC_ARM_REG_R0,rounding<<22)
    cpu.emu_start(FPSCR_WORD|1,FPSCR_WORD+4,count=1)
    for register,value in zip(input_regs,values[:3],strict=True):
        cpu.reg_write(register,value)
    store(cpu,cos,values[3])
    reads = []
    mmio = []
    cpu.hook_add(UC_HOOK_MEM_READ,lambda _cpu,_access,addr,size,*_:reads.append((addr,size)),
                 begin=cos-4,end=cos+7)
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,lambda *_:mmio.append(True),
                 begin=0x40000000,end=0xEFFFFFFF)
    cpu.emu_start(entry|1,sink,count=2000)
    assert cpu.reg_read(UC_ARM_REG_PC)==sink and not mmio
    p_left,v_left,p_right,v_right = (cpu.reg_read(register) for register in call_regs)
    assert (p_left,p_right)==(left,right)
    assert reads and all((address,size)==(cos,4) for address,size in reads)
    return (v_left,v_right),len(reads)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--native-only',action='store_true')
    modes.add_argument('--reuse',action='store_true')
    args=parser.parse_args()
    snapshot=verify_snapshot(SNAPSHOT)
    doubles,binary,startup=inventory()
    samples=cases()
    native = {(mode,index):check(binary,None,values,mode) for mode in range(4) for index,values in enumerate(samples)}
    assert {reads for _,reads in native.values()}=={4}
    assert all(native[(0,i)][0]==nearest(values) for i,values in enumerate(samples))
    drift=sum(native[(0,i)][0]!=native[(3,i)][0] for i in range(len(samples)))
    result={'tokens':doubles,'casesPerRoundingMode':len(samples),'profiles':{},
            'nativeNearestVsTowardZeroDifferent':drift,'archiveSha256':EXPECTED['bin'],'startup':startup,'rejected':guards()}
    print('mPARM',len(native),'exact call boundaries, nearest vs toward-zero differences',drift)
    if not args.native_only:
        entry,owner=fixture()
        for profile in ('debug','release'):
            out=WORK/profile
            if not args.reuse:
                built=apc.build(entry,[owner],out,profile,target=TARGET)
                assert built['sha256']==sha(out/f'{NAME}.bin')
            image=(out/f'{NAME}.bin').read_bytes()
            symbols=read_symbols(out/f'{NAME}.symbols.txt')
            actual = {(mode,index):check(image,symbols,values,mode)
                      for mode in range(4) for index,values in enumerate(samples)}
            differences=[(mode,index,expected[0],actual[(mode,index)][0])
                         for (mode,index),expected in native.items() if actual[(mode,index)][0]!=expected[0]]
            out_of_scope_ops = [
                mnemonic for mnemonic in ('vmul.f64','vdiv.f64','fpc_double') if mnemonic in
                (out/f'{NAME}.disasm.txt').read_text(encoding='ascii').casefold()]
            assert not differences,differences[:12]
            assert not out_of_scope_ops,out_of_scope_ops
            result['profiles'][profile]={'sha256':sha(out/f'{NAME}.bin'),'cases':len(actual),
                                         'cosineReadCounts':sorted({count for _,count in actual.values()})}
            print(profile,len(actual),'bit-identical boundaries')
    assert snapshot==verify_snapshot(SNAPSHOT) and sha(REFERENCE)==EXPECTED['bin'] and sha(LISTING)==EXPECTED['lst']
    WORK.mkdir(parents=True,exist_ok=True)
    (WORK/'results.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
