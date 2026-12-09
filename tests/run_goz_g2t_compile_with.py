"""Compare the GOZ-G2T indexed AddCodeLine field stores with its archive."""

import argparse
import hashlib
import itertools
import re
import struct
from unittest.mock import patch

from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import (UC_ARM_REG_C1_C0_2,UC_ARM_REG_FPEXC,UC_ARM_REG_PC,
                               UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_SP)

import apc
from compat import goz_window_compile_with as compile_with
from run_dma_config import write
from run_f767_goz_uart import EXIT, SP, build_machine, read_symbols, store
from run_goz_g2t_irq_org import LISTING, LISTING_SHA
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/goz-g2t-compile-with'
SNAPSHOT = apc.ROOT / 'legacy-snapshots/autonomy-20261206/GOZ-G2T'
NAME = 'G2TCompileWithProbe'
TARGET = 'STM32F767ZI'
COUNT = 0x2000F0FC
ARRAY = 0x2000F4B8
INPUT = 0x20040000
STRIDE = 68
ARCHIVE = (0x0800173C,0x08001868)
INDEXES = (0,1,511,1023)
LENGTHS = ((0,0),(1,0),(0,1),(3,4),(8,8))
INTEGERS = (0,1,0x80000000,0xFFFFFFFF,255,0xFF00AA13,17,0x12345678)
REALS = (0,0x3F800000,0xBF800000,0x7F800000,0x3EAAAAAB,0x80000000,0x00000001,0x7FC00001)
MAINVAR = '''unit uMainVar;
const cMaxProgramLength=1024; cParamMax=8;
type
  TCompilerState=record ProgCount:DWord; end;
  TMainVar=record
    First:array[0..251] of Byte;
    CompileState:TCompilerState;
    Tail:array[256..1207] of Byte;
  end;
  TProgramLines=record
    CommandDW:DWord;
    ArLongInt:array[0..cParamMax-1] of LongInt;
    ArReal:array[0..cParamMax-1] of Real;
  end;
var MainVar:TMainVar; absolute 0x2000F000;
implementation end.
'''


def archive():
    blocks = {'AddCodeLine':(*ARCHIVE,(0x08001868,0x0800186C)),
              'mHexToRealHL':(0x08000724,0x08000742,()),
              'mHexToDWORDHL':(0x08000744,0x080007CA,()),
              'mHexToWORDHL':(0x080007E0,0x08000862,())}
    return native(blocks,listing=LISTING,checksum=LISTING_SHA)


def extract_routine(source,kind,name):
    header = rf'^{kind}\s+{name}\s*\([^\r\n]*?\)[^\r\n]*?;[ \t]*$'
    match = re.search(header+r'\r?\n(?:var\r?\n.*?)?begin\r?\n.*?^end;',source,re.I|re.M|re.S)
    assert match is not None,name
    return match[0]


def compile_probes():
    legacy_compile = chr(10).join((SNAPSHOT/'Compile/uCompile.mpas').read_bytes().decode('cp1251').splitlines())
    legacy_parsers = chr(10).join((SNAPSHOT/'Libs/uLibProc.mpas').read_bytes().decode('cp1251').splitlines())
    routine = extract_routine(legacy_compile,'procedure','AddCodeLine')
    parser_bodies = [extract_routine(legacy_parsers,'function',name)
                     for name in ('mHexToWORDHL','mHexToDWORDHL','mHexToRealHL')]
    parsers = 'unit uLibProc;\n'+'\n'.join(body.splitlines()[0] for body in parser_bodies)
    parsers += '\nimplementation\n'+'\n'.join(parser_bodies)+'\nend.'
    compiler = f'''unit uCompile;
uses uMainVar,uLibProc,uMessage;
var arPrograms:array[0..cMaxProgramLength-1] of TProgramLines;
procedure AddCodeLine(var str:string);
implementation
{routine}
end.
'''
    units = [write(WORK/'inputs'/(name+'.mpas'),source) for name,source in (
        ('uCompile',compiler),('uMainVar',MAINVAR),('uLibProc',parsers),
        ('uMessage','unit uMessage; implementation end.'))]
    program = write(WORK/'inputs'/(NAME+'.mpas'),f'''program {NAME};
uses uCompile;
var Command:string[255];
begin AddCodeLine(Command); while true do; end.
''')
    for profile in ('debug','release'):
        pins = tuple(hashlib.sha256(path.read_bytes()).hexdigest() for path in units[:2])
        with (patch.dict(compile_with.PROFILES,{compile_with.G2T_FIX:pins}),
              patch('compat.goz_g2t_dtcm.verify_project',return_value=str(units[1]))):
            apc.build(program,units,WORK/profile,profile,target=TARGET,dtcm_layout='goz-g2t',
                      fixes=(compile_with.G2T_FIX,))


def run(image,entry,stop,array,index,command,*,symbols=None,count_address=COUNT):
    cpu = build_machine(image,symbols)
    cpu.reg_write(UC_ARM_REG_C1_C0_2,0xF00000)
    cpu.reg_write(UC_ARM_REG_FPEXC,1<<30)
    store(cpu,count_address,index)
    cpu.mem_write(INPUT,command+b'\x00')
    address = array+index*STRIDE
    cpu.mem_write(address-4,b'\xA5'*(STRIDE+8))
    cpu.reg_write(UC_ARM_REG_R0,INPUT)
    if symbols is not None:
        cpu.reg_write(UC_ARM_REG_R1,len(command))
    trace = []

    def store_result(_cpu,_access,at,size,value,name):
        trace.append((name,at-address if name=='record' else 0,size,value))

    for first,last,name in ((address-4,address+STRIDE+3,'record'),(count_address,count_address+3,'count')):
        cpu.hook_add(UC_HOOK_MEM_WRITE,store_result,name,begin=first,end=last)
    cpu.emu_start(entry|1,stop,count=30000)
    assert cpu.reg_read(UC_ARM_REG_PC)==stop
    assert cpu.reg_read(UC_ARM_REG_SP)==SP
    assert cpu.mem_read(address-4,4)==cpu.mem_read(address+STRIDE,4)==bytes([0xA5])*4
    return trace,bytes(cpu.mem_read(address,STRIDE))


def scenarios():
    for index,(ints,reals) in itertools.product(INDEXES,LENGTHS):
        command_word = 0x210000FE | ints<<16 | reals<<8
        values = (command_word,*INTEGERS[:ints],*REALS[:reals])
        offsets = (0,*range(4,4+4*ints,4),*range(36,36+4*reals,4))
        for failure in (None,0,len(values)-1,'wrong-index'):
            if failure==0 and len(values)==1:
                continue
            fields = [f'{value:08X}'.encode('ascii') for value in values]
            prefix = b'CMD:=0'+f'{(index+1)&1023 if failure=="wrong-index" else index:04X}'.encode('ascii')
            result = bytearray(b'\xA5'*STRIDE)
            expected = []
            if failure!='wrong-index':
                if failure is not None:
                    fields[failure] = b'Z'+fields[failure][1:]
                limit = len(values) if failure is None else failure+1
                for i,(offset,value) in enumerate(zip(offsets[:limit],values[:limit],strict=True)):
                    if i==failure:
                        value = 0xFFFFFFFF
                    expected.append(('record',offset,4,value))
                    struct.pack_into('<I',result,offset,value)
                if failure is None:
                    expected.append(('count',0,4,index+1))
            yield index,prefix+b''.join(fields),(expected,bytes(result))


def verify(archive_only):
    old_image = archive()
    cases = list(scenarios())
    for index,command,expected in cases:
        observed = run(old_image,ARCHIVE[0],EXIT,ARRAY,index,command)
        assert observed==expected,(index,command,observed,expected)
    print(len(cases),'archived AddCodeLine traces',flush=True)
    if archive_only:
        return
    for profile in ('debug','release'):
        out = WORK/profile
        image = (out/(NAME+'.bin')).read_bytes()
        symbols = read_symbols(out/(NAME+'.symbols.txt'))
        entry, = (value for label,value in symbols.items() if label.startswith('UCOMPILE_$$_ADDCODELINE$'))
        array = symbols['U_$UCOMPILE_$$_ARPROGRAMS']
        for index,command,expected in cases:
            observed = run(image,entry,EXIT,array,index,command,symbols=symbols)
            assert observed==expected,(profile,index,command,observed,expected)
        print(profile,len(cases),'identical 68-byte record traces',flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--archive-only',action='store_true')
    modes.add_argument('--reuse',action='store_true')
    args = parser.parse_args()
    if not (args.archive_only or args.reuse):
        compile_probes()
    verify(args.archive_only)


if __name__=='__main__':
    main()
