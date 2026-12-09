"""Check native and ARM opcodes for the HAL's operand-free DSB and ISB."""

import argparse
import hashlib
import json
from pathlib import Path
import struct

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR

import apc
import compare_targets as legacy
from compat.fixes import GOZ_WINDOW_HAL_SHA256
from compat.project import read_source
from compat.targets import TARGETS
from emulator_version import engine_info


ROOT = Path(__file__).resolve().parents[1]
HAL = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet/HAL_STM32F7xx.mpas'
WORK = ROOT/'build/f767-hal-barriers'
CORE = TARGETS['STM32F767ZI']
MARKER = 0x600D002E
OPCODES = {'DSB': bytes.fromhex('bf f3 4f 8f'), 'ISB': bytes.fromhex('bf f3 6f 8f')}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def probe():
    assert sha(HAL) == GOZ_WINDOW_HAL_SHA256
    original = read_source(HAL)[0]
    first = original.index('\r\nProcedure __DSB();')+2
    stop = original.index('//              R0     R1',first)
    declarations = 'program BarrierProbe;\nvar Results:array[0..1] of DWord;\n'
    main = 'begin\n  __DSB();\n  __ISB();\n  Results[0]:=42;\n  Results[1]:=$600D002E;\n  while true do;\nend.\n'
    return declarations+original[first:stop]+main


def observe(image,config,symbol_ranges,output):
    flash = config['flashBase']
    cpu = Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(config['cpuModel'])
    for base,size in config['regions']:
        cpu.mem_map(base,size)
    cpu.mem_write(flash,image)
    stack,reset = struct.unpack_from('<II',image)
    cpu.reg_write(UC_ARM_REG_SP,stack)
    cpu.reg_write(UC_ARM_REG_XPSR,1<<24)

    instructions = {}
    for name,(entry,size) in symbol_ranges.items():
        body = image[entry-flash:entry-flash+size]
        encoded = OPCODES[name]
        assert body.count(encoded) == 1 and all(other not in body for other in OPCODES.values() if other != encoded),body.hex()
        pc = entry+body.index(encoded)
        assert pc % 2 == 0
        instructions[pc] = (name,encoded.hex())
    events = []

    def trace(uc,pc,width,_user):
        name,encoding = instructions[pc]
        assert width == 4 and bytes(uc.mem_read(pc,width)).hex() == encoding
        events.append(name)

    def memory(uc,_access,address,width,value,_user):
        if address == output+4 and width == 4 and value == MARKER:
            events.append('marker')
            uc.emu_stop()

    for address in instructions:
        cpu.hook_add(UC_HOOK_CODE,trace,begin=address,end=address)
    cpu.hook_add(UC_HOOK_MEM_WRITE,memory,begin=output,end=output+7)
    cpu.emu_start(reset,0,count=200000)
    assert events == ['DSB','ISB','marker'],events
    assert bytes(cpu.mem_read(output,4)) == struct.pack('<I',42)
    return {'events':events,'opcodes':{name:{'address':f'0x{pc:08X}','bytes':encoding}
                                     for pc,(name,encoding) in instructions.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-only',action='store_true')
    args = parser.parse_args()
    source = WORK/'inputs/BarrierProbe.mpas'
    source.parent.mkdir(parents=True,exist_ok=True)
    source.write_bytes(probe().replace('\r\n','\n').replace('\n','\r\n').encode('ascii'))
    legacy.WORK = WORK/'native'
    compiler = legacy.prepare_native(CORE)
    out,built = legacy.build_native(compiler,CORE,source,[],options=('-SSA','-O11111114'))
    name = source.stem
    symbols = {row['name'].upper():(row['address'],row['bytes']) for row in built['symbols']}
    ranges = {barrier:symbols['___'+barrier] for barrier in OPCODES}
    native = observe((out/(name+'.bin')).read_bytes(),legacy.machine(CORE,compiler),ranges,symbols['_RESULTS'][0])
    native.update(binSha256=built['sha256'],listingSha256=sha(out/(name+'.lst')))
    print('Native DSB and ISB passed',native['opcodes'])
    if args.native_only:
        return

    report = {'target':CORE.name,'halSourceSha256':GOZ_WINDOW_HAL_SHA256,'probeSha256':sha(source),
              'hardwareTested':False,'emulator':engine_info(),'native':native,'profiles':{}}
    for profile in ('debug','release'):
        out = WORK/profile
        built = apc.build(source,[],out,profile,target=CORE.name)
        symbols = {fields[2]:(int(fields[0],16),fields[1])
                   for line in (out/(name+'.symbols.txt')).read_text().splitlines() if len(fields:=line.split()) == 3}
        code = sorted({address for address,kind in symbols.values() if kind.upper() == 'T'})
        sizes = {start:stop-start for start,stop in zip(code,code[1:])}
        ranges = {}
        for barrier in OPCODES:
            address = next(values[0] for symbol,values in symbols.items() if symbol.endswith('$___'+barrier))
            ranges[barrier] = address,sizes[address]
        output = next(values[0] for symbol,values in symbols.items() if symbol.endswith('$$_RESULTS'))
        result = observe((out/(name+'.bin')).read_bytes(),legacy.machine(CORE),ranges,output)
        result.update(binSha256=built['sha256'],disassemblySha256=sha(out/(name+'.disasm.txt')))
        report['profiles'][profile] = result
        print(profile,'DSB and ISB passed',result['opcodes'])
    (ROOT/'reports/f767-hal-barriers-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
