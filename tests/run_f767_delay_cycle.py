"""Verify Delay_Cycle Thumb encodings and counted paths."""
import hashlib
import json
from pathlib import Path
from unittest.mock import patch

from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
                     UC_MODE_MCLASS, UC_MODE_THUMB)
from unicorn.arm_const import (UC_CPU_ARM_CORTEX_M7, UC_ARM_REG_LR, UC_ARM_REG_R0,
                               UC_ARM_REG_SP, UC_ARM_REG_XPSR)

import apc
import compare_targets as legacy
import run_record_layout as layout
import run_record_strings as native_execution
from compat.delay_cycle_f767 import FIX, TARGET
from compat.fixes import GOZ_WINDOW_HAL_SHA256
from compat.project import read_source
from compat.targets import TARGETS
from emulator_version import engine_info


ROOT = Path(__file__).resolve().parents[1]
HAL = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet/HAL_STM32F7xx.mpas'
WORK = ROOT/'build/f767-hal-delay-cycle'
CORE = TARGETS[TARGET]
RETURN = 0x0800FFF0
MARKER = 0x600D002C
THUMB = bytes.fromhex('4FEA9000 0028 02D0 401E 00BF FCD1 7047')
THUMB_SUBS_IMM8 = bytes.fromhex('4FEA9000 0028 02D0 0138 00BF FCD1 7047')
COMPLETE = (*range(36),63,64,65,256,1025)
BOUNDED = (0x80000000,0xFFFFFFFE,0xFFFFFFFF)
PROBE = """program DelayCycleProbe;
uses HAL_STM32F7xx;
var Results:array[0..1] of DWord; InputCount:DWord;
begin
  InputCount:=12;
  Delay_Cycle(InputCount);
  Results[0]:=42;
  Results[1]:=$600D002C;
  while true do;
end.
"""


def write(path,source):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(source.replace('\r\n','\n').replace('\n','\r\n').encode('ascii'))
    return path


def adapter():
    assert hashlib.sha256(HAL.read_bytes()).hexdigest() == GOZ_WINDOW_HAL_SHA256
    original = read_source(HAL)[0]
    header = 'Procedure Delay_Cycle(Cycle: DWord );'
    first = original.index(header)
    stop = original.index('//\r\nFunction AbsNet',first)
    return 'unit HAL_STM32F7xx;\r\n'+header+'\r\nimplementation\r\n'+original[first:stop]+'end.\r\n'


def observe(image,entry,cycle,budget):
    cpu = Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(CORE.flash_base,0x10000)
    cpu.mem_write(CORE.flash_base,image)
    cpu.mem_map(0x20000000,0x1000)
    start_sp = 0x20000FF0
    for register,value in ((UC_ARM_REG_R0,cycle),(UC_ARM_REG_LR,RETURN|1),
                           (UC_ARM_REG_SP,start_sp),(UC_ARM_REG_XPSR,1<<24)):
        cpu.reg_write(register,value)
    path,returned = [],[]

    def code(current,address,width,_user):
        if address == RETURN:
            returned.append(True)
            current.emu_stop()
        else:
            assert entry <= address < entry+len(THUMB), hex(address)
            path.append((address-entry,width,current.reg_read(UC_ARM_REG_R0),
                         current.reg_read(UC_ARM_REG_XPSR)&0xF0000000))

    def memory(_current,_access,address,_width,_value,_user):
        raise AssertionError(f'Unexpected data memory access {address:#x}')

    cpu.hook_add(UC_HOOK_CODE,code)
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory)
    cpu.emu_start(entry|1,0,count=budget)
    assert cpu.reg_read(UC_ARM_REG_SP) == start_sp
    return {'returned':bool(returned),'instructions':len(path),
            'nops':sum(step[0]==10 for step in path),'remaining':cpu.reg_read(UC_ARM_REG_R0),
            'pathSha256':hashlib.sha256(json.dumps(path).encode()).hexdigest()}


def cases(image,entry,encodings):
    first = entry-CORE.flash_base
    actual = image[first:first+len(THUMB)]
    assert actual in encodings, actual.hex()
    observed = {}
    for value in COMPLETE:
        iterations=value>>2
        expected_count=4+3*iterations
        result=observe(image,entry,value,expected_count+1)
        assert result['returned'] and result['instructions']==expected_count, (value,result)
        assert result['nops']==iterations and result['remaining']==0, (value,result)
        observed[value]=result
    for value in BOUNDED:
        result=observe(image,entry,value,63)
        assert not result['returned'] and result['instructions']==63, (value,result)
        assert result['nops']==20 and result['remaining']==(value>>2)-20, (value,result)
        observed[value]=result
    return observed,actual.hex()


def main():
    input_path=write(WORK/'inputs/DelayCycleProbe.mpas',PROBE)
    unit=write(input_path.with_name('HAL_STM32F7xx.mpas'),adapter())
    fixture_sha=hashlib.sha256(unit.read_bytes()).hexdigest()
    legacy.WORK=WORK/'native'
    compiler=legacy.prepare_native(CORE)
    out,built=legacy.build_native(compiler,CORE,input_path,[unit],options=('-SSA','-O11111114'))
    name=input_path.stem
    native_image=(out/(name+'.bin')).read_bytes()
    native_entry,=(symbol['address'] for symbol in built['symbols'] if symbol['name'].lower()=='_delay_cycle')
    expected,native_bytes=cases(native_image,native_entry,(THUMB,))
    assert native_execution.native_values(out,built,CORE,compiler,name,1,MARKER)==[42]
    report={'target':TARGET,'halSourceSha256':GOZ_WINDOW_HAL_SHA256,'fixtureSha256':fixture_sha,
            'hardwareTested':False,'emulator':engine_info(),
            'native':{'binSha256':built['sha256'],'compilerSha256':built['inputHashes']['mPARM.exe'],
                      'listingSha256':hashlib.sha256((out/(name+'.lst')).read_bytes()).hexdigest(),
                      'entry':f'0x{native_entry:08X}','thumbBytes':native_bytes,'cases':expected},
            'profiles':{}}
    for profile in ('debug','release'):
        out=WORK/profile
        with patch('compat.fixes.GOZ_WINDOW_HAL_SHA256',fixture_sha):
            built=apc.build(input_path,[unit],out,profile,target=TARGET,fixes=(FIX,))
        image=(out/(name+'.bin')).read_bytes()
        symbols=[parts for line in (out/(name+'.symbols.txt')).read_text().splitlines() if len(parts:=line.split())==3]
        entry,=(int(parts[0],16) for parts in symbols if parts[2].startswith('HAL_STM32F7XX_$$_DELAY_CYCLE$'))
        observed,encoded=cases(image,entry,(THUMB,THUMB_SUBS_IMM8))
        assert observed==expected
        values,_=layout.observe(out,name,1,MARKER,CORE)
        assert values==[42],(profile,values)
        report['profiles'][profile]={'entry':f'0x{entry:08X}','binSha256':built['sha256'],'caseCount':len(expected),
                                     'thumbBytes':encoded,
                                     'disassemblySha256':hashlib.sha256((out/(name+'.disasm.txt')).read_bytes()).hexdigest()}
    (ROOT/'reports/f767-hal-delay-cycle-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(len(expected),'exact Delay_Cycle paths and the Pascal caller passed per ARM profile')


if __name__ == '__main__':
    main()
