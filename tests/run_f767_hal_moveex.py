"""Verify the original HAL MoveEx ABI, offset and forward byte copies."""
import argparse
import hashlib
import json
from pathlib import Path

from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
                     UC_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB)
from unicorn.arm_const import (UC_CPU_ARM_CORTEX_M7, UC_ARM_REG_LR, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_ARM_REG_SP, UC_ARM_REG_XPSR)

import apc
import compare_targets as legacy
import run_record_layout as layout
import run_record_strings as native_execution
from compat.fixes import GOZ_WINDOW_MOVEEX_HEADER, goz_window_moveex_edits, prepare_fixed_sources
from compat.project import read_source
from compat.targets import TARGETS
from emulator_version import engine_info
from run_goz_window_move_audit import FLASH_BASE, RAM_BASE, RETURN


ROOT = Path(__file__).resolve().parents[1]
HAL = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet/HAL_STM32F7xx.mpas'
WORK = ROOT/'build/f767-hal-moveex'
TARGET = TARGETS['STM32F767ZI']
MARKER = 0x600D002B
SOURCE = RAM_BASE+0x101
DELTAS = (0x202,0,-1,-3,-9,1,3,7)
OFFSETS = (0,0x123,0xF2345667)
VALUES = [0xA5,0xA5,0x11,0x11,0x11,0x11,0x11,0xA5]
PROBE = """program MoveExProbe;
uses MoveExAdapter;
var SourceBytes:array[0..4] of Byte; TargetBytes:array[0..7] of Byte;
    Results:array[0..8] of DWord; i:Byte;
begin
  for i:=0 to 4 do SourceBytes[i]:=$11+i;
  for i:=0 to 7 do TargetBytes[i]:=$A5;
  MoveEx(@SourceBytes[0],@TargetBytes[0],2,5);
  MoveEx(@TargetBytes[2],@TargetBytes[0],3,4);
  for i:=0 to 7 do Results[i]:=TargetBytes[i];
  Results[8]:=$600D002B;
  while true do;
end.
"""


def write(path,source):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(source.replace('\r\n','\n').replace('\n','\r\n').encode('ascii'))
    return path


def unit(source, stop):
    first = source.index(GOZ_WINDOW_MOVEEX_HEADER)
    return '\r\n'.join(['unit MoveExAdapter;',GOZ_WINDOW_MOVEEX_HEADER,
                        'implementation',source[first:stop],'end.',''])


def initial():
    contents = bytearray(b'\xa5'*0x800)
    first = SOURCE-RAM_BASE
    contents[first:first+96] = bytes(range(0x10,0x70))
    return contents


def observe(image,entry,size,delta,offset,budget=1500):
    cpu = Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(FLASH_BASE,0x10000)
    cpu.mem_write(FLASH_BASE,image)
    cpu.mem_map(RAM_BASE,0x1000)
    cpu.mem_write(RAM_BASE,bytes(initial()))
    destination = SOURCE+delta
    base = (destination-offset)&0xffffffff
    for register,value in ((UC_ARM_REG_R0,SOURCE),(UC_ARM_REG_R1,base),(UC_ARM_REG_R2,offset),
                           (UC_ARM_REG_R3,size),(UC_ARM_REG_LR,RETURN|1),(UC_ARM_REG_SP,RAM_BASE+0xff0),
                           (UC_ARM_REG_XPSR,1<<24)):
        cpu.reg_write(register,value)
    returned, trace = [], []

    def code(current,address,_width,_user):
        if address == RETURN:
            returned.append(True)
            current.emu_stop()

    def memory(current,access,address,width,value,_user):
        if RAM_BASE <= address < RAM_BASE+0x800:
            if access == UC_MEM_WRITE:
                trace.append(('write',address,width,value))
            else:
                value = int.from_bytes(current.mem_read(address,width),'little')
                trace.append(('read',address,width,value))

    cpu.hook_add(UC_HOOK_CODE,code)
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory)
    cpu.emu_start(entry|1,0,count=budget)
    actual = bytes(cpu.mem_read(RAM_BASE,0x800))
    return bool(returned), trace, actual, cpu.reg_read(UC_ARM_REG_R3)


def oracle(size,delta):
    memory = initial()
    events = []
    for i in range(size):
        src,dst=SOURCE+i,SOURCE+delta+i
        value=memory[src-RAM_BASE]
        events.extend((('read',src,1,value),('write',dst,1,value)))
        memory[dst-RAM_BASE]=value
    return events,bytes(memory)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-only',action='store_true',help='Compile and verify the mPARM probe only')
    options = parser.parse_args()
    original = read_source(HAL)[0]
    original_bytes = HAL.read_bytes()
    fixed, remaining, applied = prepare_fixed_sources([HAL],[original],('goz-window-moveex',))
    assert not remaining and len(applied) == 1
    (start,end,_), = goz_window_moveex_edits(original)
    assert fixed[0][:start] == original[:start] and fixed[0][end:] == original[end:]
    native_main = write(WORK/'inputs/native/MoveExProbe.mpas',PROBE)
    native_unit = write(native_main.with_name('MoveExAdapter.mpas'),unit(original,end))
    legacy.WORK = WORK/'native'
    compiler = legacy.prepare_native(TARGET)
    path,built = legacy.build_native(compiler,TARGET,native_main,[native_unit],options=('-SSA','-O11111114'))
    name = native_main.stem
    old = (path/(name+'.bin')).read_bytes()
    old_entry, = (symbol['address'] for symbol in built['symbols'] if symbol['name'].lower() == '_moveex')
    native_values = native_execution.native_values(path,built,TARGET,compiler,name,8,MARKER)
    assert native_values == VALUES, native_values
    matrix = {}
    for size in range(1,65):
        for delta in DELTAS:
            for offset in OFFSETS:
                returned,trace,memory,_ = observe(old,old_entry,size,delta,offset)
                assert returned and (trace,memory) == oracle(size,delta), (size,delta,offset,trace)
                matrix[size,delta,offset] = trace,memory
    returned,trace,memory,tail = observe(old,old_entry,0,0x202,0x123,budget=64)
    writes = sum(operation=='write' for operation,_,_,_ in trace)
    assert not returned and writes > 0 and tail >= 0xFFFFFFC0, (returned,writes,tail)
    assert memory == oracle(writes,0x202)[1]
    zero = {'returned':returned,'budget':64,'reads':len(trace)-writes,'writes':writes,'r3':f'0x{tail:08X}'}
    print(len(matrix),'positive native MoveEx traces and bounded zero:',zero)
    if options.native_only:
        return
    report = {
        'target':TARGET.name,'sourceFix':applied[0],'hardwareTested':False,'emulator':engine_info(),
        'mPARM':{'binSha256':built['sha256'],'compilerSha256':built['inputHashes']['mPARM.exe'],
                 'listingSha256':hashlib.sha256((path/(name+'.lst')).read_bytes()).hexdigest(),
                 'entry':f'0x{old_entry:08X}','callerValues':native_values,'zero':zero},
        'matrix':{'sizes':[1,64],'overlapDeltas':list(DELTAS),'offsets':list(OFFSETS),'count':len(matrix)},
        'profiles':{},
    }
    arm_main = write(WORK/'inputs/arm/MoveExProbe.mpas',PROBE)
    arm_unit = write(arm_main.with_name('MoveExAdapter.mpas'),unit(fixed[0],end))
    for profile in ('debug','release'):
        out = WORK/profile
        result = apc.build(arm_main,[arm_unit],out,profile,target=TARGET.name)
        image = (out/(name+'.bin')).read_bytes()
        symbols = [parts for line in (out/(name+'.symbols.txt')).read_text().splitlines() if len(parts:=line.split()) == 3]
        entry, = (int(parts[0],16) for parts in symbols if parts[2].startswith('MOVEEXADAPTER_$$_MOVEEX$'))
        for (size,delta,offset),expected in matrix.items():
            returned,trace,memory,_ = observe(image,entry,size,delta,offset)
            assert returned and (trace,memory)==expected, (profile,size,delta,offset,trace)
        for offset in OFFSETS:
            returned,trace,memory,_ = observe(image,entry,0,0x202,offset,budget=64)
            assert returned and not trace and memory==initial(), (profile,offset,returned,trace)
        values,_ = layout.observe(out,name,8,MARKER,TARGET)
        assert values == VALUES, (profile,values)
        report['profiles'][profile] = {
            'entry':f'0x{entry:08X}','binSha256':result['sha256'],'callerValues':values,
            'disassemblySha256':hashlib.sha256((out/(name+'.disasm.txt')).read_bytes()).hexdigest(),
            'positiveObservations':len(matrix),'zeroObservations':len(OFFSETS),
        }
    assert HAL.read_bytes() == original_bytes
    (ROOT/'reports/f767-hal-moveex-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(len(matrix),'positive MoveEx traces, zero and both Pascal callers passed per ARM profile')


if __name__ == '__main__':
    main()
