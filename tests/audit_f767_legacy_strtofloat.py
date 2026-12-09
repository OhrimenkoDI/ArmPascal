"""Explore the installed mPARM StrToFloat in a bounded Cortex-M7 model."""

import hashlib
import json
from pathlib import Path
import struct

from unicorn import UC_HOOK_MEM_READ
from unicorn.arm_const import (UC_ARM_REG_FPSCR, UC_ARM_REG_LR, UC_ARM_REG_PC,
                               UC_ARM_REG_R0, UC_ARM_REG_S0, UC_ARM_REG_SP)

import compare_targets as legacy
from compat.targets import TARGETS
from emulator_version import engine_info
from run_goz_f401_full import adxl
from run_record_strings import native_values


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT/'build/f767-legacy-strtofloat'
CORE = TARGETS['STM32F767ZI']
MARKER = 0x600D002F
TEXTS = ('','-','.', '-.','.5','-.5','+.5','0','-0','42','-42','0.','-0.','0.0','-0.0',
         '1.','42.','-42.','1.25','-1.25','+1.25',' 1.25','1.25 ','1,25','1.25e2','1e2',
         '1.2.3','1.-2','1.a2','NaN','Inf','0123.45','0.100000009','1.000000059','10.123456789',
         '123456789.123456789','-12345678.123456789','1234567890.1','-123456789.1',
         '1.123456789','1.1234567890','123456789012345678901.1','1.25\0garbage')
SLOT_SEEDS = (0,1,7,9,253)
PROBE = """program StrToFloatProbe;
var Results:array[0..1] of DWord; Text:string[50]; Number:Real;
begin
  Text:='1.5';
  Number:=StrToFloat(Text);
  if Number=1.5 then Results[0]:=42;
  Results[1]:=$600D002F;
  while true do;
end.
"""


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inspect(image, flash, stop, entry):
    cpu,_ = adxl.prepare_image(image,CORE,flash_base=flash,stop_before=stop)
    scratch = 0x30000000
    cpu.mem_map(scratch,0x1000)
    cpu.mem_write(scratch,bytes.fromhex('e1ee100a7047'))  # vmsr FPSCR,r0; bx lr
    input_address = scratch+0x100
    sp = cpu.reg_read(UC_ARM_REG_SP)
    observed_reads = []

    def source_read(_uc,_access,address,width,_value,_user):
        observed_reads.append((address-input_address,width))

    cpu.hook_add(UC_HOOK_MEM_READ,source_read,begin=input_address,end=input_address+0x1ff)

    def call(address):
        cpu.reg_write(UC_ARM_REG_LR,stop|1)
        cpu.emu_start(address|1,0,count=200000)
        assert cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == sp

    def observe(text,slot_seed,rounding):
        raw = text.encode('ascii')
        cpu.mem_write(input_address,raw+b'\0'+b'\xa5'*(511-len(raw)))
        cpu.mem_write(sp-512,b'\0'*512)
        cpu.mem_write(sp-48+13,bytes([slot_seed]))
        cpu.reg_write(UC_ARM_REG_R0,rounding<<22)
        call(scratch)
        observed_reads.clear()
        cpu.reg_write(UC_ARM_REG_R0,input_address)
        call(entry)
        bits = cpu.reg_read(UC_ARM_REG_S0)
        value = struct.unpack('<f',struct.pack('<I',bits))[0]
        return {'resultBits':f'{bits:08X}','resultAsFloat':value,'fpscr':f'{cpu.reg_read(UC_ARM_REG_FPSCR):08X}',
                'lastInputByteRead':max(offset+width-1 for offset,width in observed_reads),
                'inputReads':len(observed_reads)}

    samples = [{'text':text,'rounding':mode,**observe(text,0,mode)} for text in TEXTS for mode in range(4)]
    seeded = [{'text':text,'initialPointIndexSlot':seed,**observe(text,seed,0)}
              for text in ('','0','42','-42','.5','1.25') for seed in SLOT_SEEDS]
    values = {(row['text'],row['rounding']):row['resultBits'] for row in samples}
    assert [values['1.25',mode] for mode in range(4)] == ['3FA00000','3FA00001','3F9FFFFF','3F9FFFFF']
    assert values['-0.0',0] == '80000000' and values['-.5',0] == 'BF000000'
    observations = {(row['text'],row['initialPointIndexSlot']):row for row in seeded}
    assert observations['42',0]['lastInputByteRead'] == 255 and observations['42',0]['resultBits'] == '00000000'
    assert observations['42',1]['lastInputByteRead'] == 2 and observations['42',1]['resultBits'] == '43C80000'
    assert all(observations['.5',seed]['lastInputByteRead'] == 255 for seed in SLOT_SEEDS)
    return samples,seeded


def main():
    source = WORK/'inputs/StrToFloatProbe.mpas'
    source.parent.mkdir(parents=True,exist_ok=True)
    source.write_bytes(PROBE.replace('\n','\r\n').encode('ascii'))
    legacy.WORK = WORK/'native'
    compiler = legacy.prepare_native(CORE)
    out,built = legacy.build_native(compiler,CORE,source,[],options=('-SSA','-O11111114'),
                                    libraries=('__Lib_String.emcl',))
    name = source.stem
    image = out/(name+'.bin')
    listing = out/(name+'.lst')
    symbols = {row['name'].lower():row['address'] for row in built['symbols']}
    assert native_values(out,built,CORE,compiler,name,1,MARKER) == [42]
    samples,seeded = inspect(image.read_bytes(),legacy.machine(CORE,compiler)['flashBase'],
                             symbols['_main'],symbols['_strtofloat'])
    report = {'target':CORE.name,'hardwareTested':False,'probeSha256':sha(source),'binSha256':sha(image),
              'listingSha256':sha(listing),'emulator':engine_info(),'mparmInputs':built['inputHashes'],
              'cases':samples,'pointIndexStackSeedTests':seeded}
    (WORK/'native.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(len(samples), 'native input and rounding probes,', len(seeded),'point-index stack seeds')


if __name__ == '__main__':
    main()
