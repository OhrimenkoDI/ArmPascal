"""Check the scoped GOZ-Window conversion against the native F767 oracle."""

import json
from pathlib import Path
import re

from unicorn import UC_HOOK_MEM_READ
from unicorn.arm_const import (UC_ARM_REG_FPSCR, UC_ARM_REG_LR, UC_ARM_REG_PC,
                               UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP)

import apc
import audit_f767_legacy_strtofloat as native
import run_record_layout as layout
from run_goz_f401_full import adxl


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT/'build/f767-goz-window-strtofloat'
RUNTIME = ROOT/'compat/runtime/APCGozWindowReal.pas'
CORE = native.CORE
MARKER = 0x600D0030
PROBE = """program GozDecimalProbe;
uses APCGozWindowReal;
var Results:array[0..1] of DWord; Input:array[0..7] of Byte; Number:Real;
begin
  Input[0]:=49;
  Input[1]:=46;
  Input[2]:=53;
  Input[3]:=0;
  Number:=APCGozWindowReal.ParseDecimal(Input);
  if Number=1.5 then Results[0]:=42;
  Results[1]:=$600D0030;
  while true do;
end.
"""


def reference_form(text):
    text = text.split('\0',1)[0]
    if not re.fullmatch(r'-?[0-9]*\.[0-9]*',text):
        return False
    point = text.index('.')
    return 1 <= point <= 9 and len(text)-point <= 10


def inspect(image,symbols,oracle):
    stop = symbols['PASCALMAIN']
    entry, = (address for symbol,address in symbols.items()
              if symbol.startswith('APCGOZWINDOWREAL_$$_PARSEDECIMAL$') and symbol.endswith('$$SINGLE'))
    cpu,_ = adxl.prepare_image(image,CORE,flash_base=CORE.flash_base,stop_before=stop)
    scratch = 0x30000000
    cpu.mem_map(scratch,0x1000)
    cpu.mem_write(scratch,bytes.fromhex('e1ee100a7047'))  # vmsr FPSCR,r0; bx lr
    buffer = scratch+0x100
    sp = cpu.reg_read(UC_ARM_REG_SP)
    reads = []

    def source_read(_uc,_access,address,width,_value,_user):
        reads.append((address-buffer,width))

    cpu.hook_add(UC_HOOK_MEM_READ,source_read,begin=buffer,end=buffer+0x1ff)

    def call(address):
        cpu.reg_write(UC_ARM_REG_LR,stop|1)
        cpu.emu_start(address|1,0,count=2000)
        assert cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == sp

    def observe(data,high,mode):
        cpu.mem_write(buffer,b'\xa5'*512)
        if data:
            cpu.mem_write(buffer,data)
        reads.clear()
        cpu.reg_write(UC_ARM_REG_R0,mode<<22)
        call(scratch)
        cpu.reg_write(UC_ARM_REG_R0,buffer)
        cpu.reg_write(UC_ARM_REG_R1,high&0xffffffff)
        call(entry)
        assert all(0 <= offset <= high and width == 1 for offset,width in reads),(data,high,reads)
        return f'{cpu.reg_read(UC_ARM_REG_R0):08X}',f'{cpu.reg_read(UC_ARM_REG_FPSCR):08X}'

    equal = invalid = 0
    for row in oracle['cases']:
        text,mode = row['text'],row['rounding']
        data = text.encode('ascii')+b'\0'
        value,fpscr = observe(data,len(data)-1,mode)
        assert observe(data,500,mode) == (value,fpscr)
        assert all(offset <= len(data.split(b'\0',1)[0]) for offset,_ in reads)
        if reference_form(text):
            assert (value,fpscr) == (row['resultBits'],row['fpscr']),(row,value,fpscr)
            assert max(offset for offset,_ in reads) == len(data.split(b'\0',1)[0])
            equal += 1
        else:
            assert (value,fpscr) == ('00000000',f'{mode<<22:08X}'),(row,value,fpscr)
            invalid += 1
    for data in (b'',b'1',b'1.5',b'123456789.123456789',b'1.'+b'5'*499):
        assert observe(data,len(data)-1,0) == ('00000000','00000000')
    assert max(offset for offset,_ in reads) == 20
    return {'nativeMatches':equal,'invalidControlledZero':invalid,'unterminatedOrEmptyCapacity':5,
            'repeatedWithLegacyString500Capacity':equal+invalid}


def main():
    native.main()
    oracle = json.loads((native.WORK/'native.json').read_text(encoding='utf-8'))
    source = WORK/'inputs/GozDecimalProbe.mpas'
    source.parent.mkdir(parents=True,exist_ok=True)
    source.write_bytes(PROBE.replace('\n','\r\n').encode('ascii'))
    name = source.stem
    report = {'target':CORE.name,'hardwareTested':False,'probeSha256':native.sha(source),
              'runtimeSha256':native.sha(RUNTIME),'nativeBinSha256':oracle['binSha256'],
              'nativeListingSha256':oracle['listingSha256'],'profiles':{}}
    for profile in ('debug','release'):
        out = WORK/profile
        apc.build(source,[],out,profile,target=CORE.name)
        symbols = {parts[2]:int(parts[0],16) for line in (out/(name+'.symbols.txt')).read_text().splitlines()
                   if len(parts:=line.split()) == 3}
        image = out/(name+'.bin')
        result = inspect(image.read_bytes(),symbols,oracle)
        values,_ = layout.observe(out,name,1,MARKER,CORE)
        assert values == [42],(profile,values)
        result.update(binSha256=native.sha(image),disassemblySha256=native.sha(out/(name+'.disasm.txt')))
        report['profiles'][profile] = result
        print(profile,result['nativeMatches'],'native matches;',result['invalidControlledZero'],'controlled zeros')
    (ROOT/'reports/f767-goz-window-strtofloat-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
