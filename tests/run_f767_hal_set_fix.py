"""Verify the exact GOZ-Window HAL __Set DWord/DWord binding on ARM."""
import hashlib
import json
from pathlib import Path
import struct
from unittest.mock import patch

from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
                     UC_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB)
from unicorn.arm_const import (UC_CPU_ARM_CORTEX_M7, UC_ARM_REG_LR, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_SP, UC_ARM_REG_XPSR)

import apc
import compare_targets as legacy
import run_record_layout as layout
import run_record_strings as native_execution
from compat.fixes import GOZ_WINDOW_SET_HEADER, goz_window_hal_set_edits, prepare_fixed_sources
from compat.project import read_source
from compat.targets import TARGETS
from emulator_version import engine_info


ROOT = Path(__file__).resolve().parents[1]
HAL = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet/HAL_STM32F7xx.mpas'
WORK = ROOT/'build/f767-hal-set'
TARGET = TARGETS['STM32F767ZI']
MARKER = 0x600D002A
VALUES = [0x11223344,0xF2345678,0x50607080,0x91ABBCCD,0xAABBCCDD]
VALUES_TEXT = """program HALSetProbe;
uses SetAdapter;
type TBlock=record BeforeA,PayloadA,Between,PayloadB,AfterB:DWord; end;
var Block:TBlock; StoreAddress:DWord; Results:array[0..5] of DWord;
begin
  Block.BeforeA:=$11223344; Block.Between:=$50607080; Block.AfterB:=$AABBCCDD;
  StoreAddress:=DWord(@Block.PayloadA); __Set(StoreAddress,$F2345678);
  StoreAddress:=DWord(@Block.PayloadB); __Set(StoreAddress,$91ABBCCD);
  Results[0]:=Block.BeforeA; Results[1]:=Block.PayloadA; Results[2]:=Block.Between;
  Results[3]:=Block.PayloadB; Results[4]:=Block.AfterB; Results[5]:=$600D002A;
  while true do;
end.
"""


def write(path,source):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(source.replace('\r\n','\n').replace('\n','\r\n').encode('ascii'))
    return path


def adapter(source, end):
    header = source.rindex(GOZ_WINDOW_SET_HEADER)
    return '\r\n'.join(['unit SetAdapter;',GOZ_WINDOW_SET_HEADER,'implementation',source[header:end],'end.',''])


def observe(image, entry, address, value):
    cpu = Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    flash = TARGET.flash_base
    returned = flash+0xfff0
    cpu.mem_map(flash,0x10000)
    cpu.mem_write(flash,image)
    cpu.mem_map(0x20000000,0x1000)
    cpu.mem_map(0x40028000,0x1000)
    cpu.mem_write(address-1,b'\xa5'*6)
    for register, data in ((UC_ARM_REG_R0,address),(UC_ARM_REG_R1,value),
                           (UC_ARM_REG_LR,returned|1),(UC_ARM_REG_SP,0x20000ff0),
                           (UC_ARM_REG_XPSR,1<<24)):
        cpu.reg_write(register,data)
    finished = []
    events = []

    def code(current,pc,_size,_user):
        if pc == returned:
            finished.append(True)
            current.emu_stop()

    def access(_current,kind,where,width,data,_user):
        if address-4 <= where <= address+7:
            events.append(('write' if kind == UC_MEM_WRITE else 'read',where,width,data))

    cpu.hook_add(UC_HOOK_CODE,code)
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,access)
    cpu.emu_start(entry|1,0,count=100)
    assert finished and events == [('write',address,4,value)], (entry,address,events)
    assert cpu.mem_read(address-1,6) == b'\xa5'+struct.pack('<I',value)+b'\xa5'
    return events


def exercise(image, entry):
    addresses = (0x20000100,0x20000101,0x20000102,0x20000103,0x40028010)
    return [observe(image,entry,address,value) for address in addresses
            for value in (0,0x89ABCDEF,0xFFFFFFFF)]


def native_default_call(compiler, source, unit):
    legacy.WORK = WORK/'native-default'
    path,built = legacy.build_native(compiler,TARGET,source,[unit])
    entry, = (symbol['address'] for symbol in built['symbols'] if symbol['name'].lower() == '___set')
    observed = {}

    def trace_cpu(*args):
        cpu = Uc(*args)
        start = cpu.emu_start

        def registers(current,pc,_size,_user):
            if pc == entry and not observed:
                stack = current.reg_read(UC_ARM_REG_SP)
                observed.update(r0=current.reg_read(UC_ARM_REG_R0),r1=current.reg_read(UC_ARM_REG_R1),
                                stack=list(struct.unpack('<II',current.mem_read(stack,8))))

        def emu_start(*args,**kwargs):
            cpu.hook_add(UC_HOOK_CODE,registers)
            return start(*args,**kwargs)

        cpu.emu_start = emu_start
        return cpu

    with patch('run_record_strings.Uc',side_effect=trace_cpu):
        try:
            native_execution.native_values(path,built,TARGET,compiler,source.stem,5,MARKER)
        except RuntimeError as error:
            assert 'UC_ERR_WRITE_UNMAPPED' in str(error), error
        else:
            raise AssertionError('The unoptimized native ABI unexpectedly completed the caller')
    assert observed['r0'] == VALUES[1] and observed['stack'] == [observed['r1'],VALUES[1]], observed
    listing = path/(source.stem+'.lst')
    return {'binSha256':built['sha256'],'listingSha256':hashlib.sha256(listing.read_bytes()).hexdigest(),
            'entry':f'0x{entry:08X}','registersAtEntry':observed,'result':'UC_ERR_WRITE_UNMAPPED'}


def main():
    original = read_source(HAL)[0]
    original_bytes = HAL.read_bytes()
    fixed, remaining, applied = prepare_fixed_sources([HAL],[original],('goz-window-hal-set',))
    assert not remaining and len(applied) == 1
    (start,end,_), = goz_window_hal_set_edits(original)
    assert fixed[0][:start] == original[:start] and fixed[0][end:] == original[end:]
    native_main = write(WORK/'inputs/native/HALSetProbe.mpas',VALUES_TEXT)
    native_unit = write(native_main.with_name('SetAdapter.mpas'),adapter(original,end))
    legacy.WORK = WORK/'native'
    compiler = legacy.prepare_native(TARGET)
    path,built = legacy.build_native(compiler,TARGET,native_main,[native_unit],options=('-SSA','-O11111114'))
    image = (path/(native_main.stem+'.bin')).read_bytes()
    listing_file = path/(native_main.stem+'.lst')
    entry, = (symbol['address'] for symbol in built['symbols'] if symbol['name'].lower() == '___set')
    assert image[entry-TARGET.flash_base:entry-TARGET.flash_base+4] == b'\x01\x60\x70\x47'
    native_values = native_execution.native_values(path,built,TARGET,compiler,native_main.stem,5,MARKER)
    assert native_values == VALUES, native_values
    expected = exercise(image,entry)
    default_call = native_default_call(compiler,native_main,native_unit)
    report = {'target':TARGET.name,'hardwareTested':False,'sourceFix':applied[0],'emulator':engine_info(),
              'mPARM':{'binSha256':built['sha256'],'compilerSha256':built['inputHashes']['mPARM.exe'],
                       'listingSha256':hashlib.sha256(listing_file.read_bytes()).hexdigest(),
                       'entry':f'0x{entry:08X}','opcodes':'6001 4770','values':native_values,'trace':expected,
                       'options':['-SSA','-O11111114'],'defaultCall':default_call},
              'profiles':{}}
    arm_main = write(WORK/'inputs/arm/HALSetProbe.mpas',VALUES_TEXT)
    arm_unit = write(arm_main.with_name('SetAdapter.mpas'),adapter(fixed[0],end))
    for profile in ('debug','release'):
        out = WORK/profile
        result = apc.build(arm_main,[arm_unit],out,profile,target=TARGET.name)
        name = arm_main.stem
        image = (out/(name+'.bin')).read_bytes()
        symbols = [line.split() for line in (out/(name+'.symbols.txt')).read_text().splitlines()]
        entry, = (int(parts[0],16) for parts in symbols if len(parts)==3 and parts[2].startswith('SETADAPTER_$$_'))
        assert exercise(image,entry) == expected
        values,_ = layout.observe(out,name,5,MARKER,TARGET)
        assert values == VALUES, (profile,values)
        if profile == 'release':
            assert image[entry-TARGET.flash_base:entry-TARGET.flash_base+4] == b'\x01\x60\x70\x47'
        report['profiles'][profile] = {
            'entry':f'0x{entry:08X}','binSha256':result['sha256'],'values':values,
            'disassemblySha256':hashlib.sha256((out/(name+'.disasm.txt')).read_bytes()).hexdigest(),
            'observations':len(expected),
        }
    assert HAL.read_bytes() == original_bytes
    (ROOT/'reports/f767-hal-set-fix-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print('15 address/value probes and Pascal callers matched native __Set in both ARM profiles')


if __name__ == '__main__':
    main()
