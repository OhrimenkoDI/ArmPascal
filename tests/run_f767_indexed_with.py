"""Probe evaluation of the indexed record used by GOZ-Window AddCodeLine."""

import argparse
import hashlib
import json
from pathlib import Path
import struct

from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ,
                     UC_MODE_MCLASS, UC_MODE_THUMB)
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_XPSR

import apc
import compare_targets as legacy
from compat.project import read_source
from compat.targets import TARGETS
from emulator_version import engine_info


ROOT = Path(__file__).resolve().parents[1]
OWNER = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/VarConst/uMainVar.mpas'
OWNER_SHA = 'e2401d25bce6c9384d43a0aff0c8e7969a627d73bce1ac206f0d019a2d6c0b67'
WORK = ROOT/'build/f767-indexed-with'
CORE = TARGETS['STM32F767ZI']
ROW_COUNT = 1024
ROW_BYTES = 68
INDEX_OFFSET = 112
CASES = ((0,1,False),(513,7,False),(1023,1022,False),(3,4,True))
WRITES = ((0,0xF1234567),(4,0x12345678),(32,0xffffffff),(36,0x3fc00000),(64,0xc0100000))
BODY = """
var
  MainVar:tMainVar;
  arPrograms:array[0..cMAXProgramLength-1] of tProgramLines;
  NextIndex,EarlyExit:DWord;

procedure ChangeIndex();
begin
  MainVar.CompileState.ProgCount:=NextIndex;
end;

procedure StoreLine();
begin
  with arPrograms[MainVar.CompileState.ProgCount] do begin
    CommandDW:=$F1234567;
    ChangeIndex();
    if EarlyExit<>0 then exit;
    ArLongint[0]:=$12345678;
    ArLongint[7]:=-1;
    ArReal[0]:=1.5;
    ArReal[7]:=-2.25;
  end;
end;

begin
  StoreLine();
  while true do;
end.
"""


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_file():
    assert sha(OWNER) == OWNER_SHA
    original = read_source(OWNER)[0]
    first = original.index('\r\nconst\r\n')+2
    stop = original.index('\r\nvar\r\n',first)
    code = 'program IndexedWithProbe;\n'+original[first:stop]+BODY
    path = WORK/'inputs/IndexedWithProbe.mpas'
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(code.replace('\r\n','\n').replace('\n','\r\n').encode('cp1251'))
    return path


def observe(image,config,symbols):
    entry,stop,mainvar,programs,next_index,early_exit = symbols
    cpu = Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(config['cpuModel'])
    for base,size in config['regions']:
        cpu.mem_map(base,size)
    cpu.mem_write(config['flashBase'],image)
    sp,reset = struct.unpack_from('<II',image)
    cpu.reg_write(UC_ARM_REG_SP,sp)
    cpu.reg_write(UC_ARM_REG_XPSR,1<<24)

    def at_main(current,_address,_width,_user):
        current.emu_stop()

    cpu.hook_add(UC_HOOK_CODE,at_main,begin=stop,end=stop)
    cpu.emu_start(reset,0,count=500000)
    assert cpu.reg_read(UC_ARM_REG_PC) == stop
    original_sp = cpu.reg_read(UC_ARM_REG_SP)
    index = mainvar+INDEX_OFFSET
    trace = []

    def global_access(current,access,address,width,value,_user):
        read = access == UC_MEM_READ
        assert width == 4
        value = struct.unpack('<I',current.mem_read(address,width))[0] if read else value&0xffffffff
        label = 'index' if address == index else 'array'
        relative = 0 if label == 'index' else address-programs
        trace.append((label,'read' if read else 'write',relative,width,value))

    for low,high in ((index,index+3),(programs,programs+ROW_COUNT*ROW_BYTES-1)):
        cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,global_access,begin=low,end=high)

    def write(address,value):
        cpu.mem_write(address,struct.pack('<I',value))

    observed = []
    for start,new,exits in CASES:
        trace.clear()
        old_row,new_row = (programs+ROW_BYTES*n for n in (start,new))
        cpu.mem_write(old_row,b'\xa5'*ROW_BYTES)
        cpu.mem_write(new_row,b'\xa5'*ROW_BYTES)
        write(index,start)
        write(next_index,new)
        write(early_exit,int(exits))
        cpu.reg_write(UC_ARM_REG_LR,stop|1)
        cpu.emu_start(entry|1,0,count=200)
        assert cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == original_sp
        expected = [('index','read',0,4,start),('array','write',start*ROW_BYTES,4,WRITES[0][1]),
                    ('index','write',0,4,new)]
        if not exits:
            expected.extend(('array','write',start*ROW_BYTES+offset,4,value) for offset,value in WRITES[1:])
        assert trace == expected,(start,new,trace,expected)
        assert bytes(cpu.mem_read(new_row,ROW_BYTES)) == b'\xa5'*ROW_BYTES
        observed.append({'initialIndex':start,'changedIndex':new,'earlyExit':exits,'trace':list(trace)})
    return observed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-only',action='store_true')
    args = parser.parse_args()
    source = source_file()
    name = source.stem
    legacy.WORK = WORK/'native'
    compiler = legacy.prepare_native(CORE)
    out,built = legacy.build_native(compiler,CORE,source,[],options=('-SSA','-O11111114'))
    paths = {'bin':out/(name+'.bin'),'listing':out/(name+'.lst')}
    symbols = {row['name'].upper():(row['address'],row['bytes']) for row in built['symbols']}
    assert symbols['_ARPROGRAMS'][1] == ROW_COUNT*ROW_BYTES
    globals_ = ('MAINVAR','ARPROGRAMS','NEXTINDEX','EARLYEXIT')
    addresses = [symbols['_'+key][0] for key in ('STORELINE','MAIN',*globals_)]
    cases = observe(paths['bin'].read_bytes(),legacy.machine(CORE,compiler),addresses)
    print(len(cases),'native indexed WITH paths passed')
    if args.native_only:
        return

    report = {'target':CORE.name,'ownerSha256':OWNER_SHA,'probeSha256':sha(source),
              'hardwareTested':False,'emulator':engine_info(),'traces':cases,
              'native':{k+'Sha256':sha(p) for k,p in paths.items()},'profiles':{}}
    for profile in ('debug','release'):
        out = WORK/profile
        apc.build(source,[],out,profile,target=CORE.name)
        symbols = {fields[2]:int(fields[0],16) for line in (out/(name+'.symbols.txt')).read_text().splitlines()
                   if len(fields:=line.split()) == 3}
        addresses = [symbols['P$INDEXEDWITHPROBE_$$_STORELINE'],symbols['PASCALMAIN']]
        addresses.extend(symbols['U_$P$INDEXEDWITHPROBE_$$_'+key] for key in globals_)
        image = out/(name+'.bin')
        assert observe(image.read_bytes(),legacy.machine(CORE),addresses) == cases
        report['profiles'][profile] = {'binSha256':sha(image),'disassemblySha256':sha(out/(name+'.disasm.txt'))}
        print(profile,len(cases),'indexed WITH paths matched native')
    (ROOT/'reports/f767-indexed-with-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
