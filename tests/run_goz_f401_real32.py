"""Reproduce the smaller GozStend build and compare its telemetry arithmetic to mPARM."""

import argparse
import json
from pathlib import Path
import random
import re
import struct

import apc
import compare_goz_f401_adxl_native as native
import run_goz_f401_full as full
from run_systick_legacy import sha
from unicorn import UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_FPSCR, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP


ROOT = full.ROOT
TARGET = full.TARGET
WORK = ROOT/'build/goz-f401-real32/fixed'
CHANNELS = '123UI'
AXES = 'XYZ'
UNITS = {'h':'uHX711', 'a':'uADXL345Soft', 't':'uTimer401'}
EXPORTED = {'demo', 'state13', 'stateui', *('tenzo'+c.lower() for c in CHANNELS), *('acc'+a.lower() for a in AXES)}
ROUTINES = {'h':'HX711Realtime', 'a':'ADXL34Realtime'}
REMOVED = {'float64_div', 'float64_mul', 'float64_add', 'float64_sub', 'float64_to_float32'}


def build_native_model(oracle):
    bin_row = oracle['artifacts']['bin']
    lst_row = oracle['artifacts']['lst']
    assert sha(ROOT/bin_row['path']) == bin_row['sha256']
    assert sha(ROOT/lst_row['path']) == lst_row['sha256']
    listing = (ROOT/lst_row['path']).read_text(encoding='cp1251')
    stop = int(re.search(r'^;F401\.mpas, \d+ ::[^\n]*RecBufToBuffer\(RecBuf,Buffer\);\n0x([\dA-Fa-f]+)',
                         listing, re.M)[1], 16)
    entries = {unit:int(re.search(rf'^_{name}:\n(?:;[^\n]*\n)*0x(\w+)',listing,re.M)[1],16)
               for unit,name in ROUTINES.items()}
    addresses = {name.lower():int(value,16)
                 for value,name in re.findall(r'^(0x200[\da-f]+)\s+\[\d+\]\s+(\w+)\s*$',listing,re.M|re.I)}
    cpu,_ = full.adxl.prepare_image((ROOT/bin_row['path']).read_bytes(), TARGET, flash_base=0,
                                    stop_before=stop, prepare_mmio=native.native_clock_model)

    def address(unit, name):
        prefix = '_' if name.lower() in EXPORTED else UNITS[unit]+'_'
        return addresses[(prefix+name).lower()]

    return cpu, stop, entries, address


def build_arm_model(image, symbols):
    stop = symbols['PASCALMAIN']
    cpu,_ = full.adxl.prepare_image(image, TARGET, flash_base=TARGET.flash_base, stop_before=stop)
    entries = {unit:symbols[f'{UNITS[unit].upper()}_$$_{name.upper()}'] for unit,name in ROUTINES.items()}

    def address(unit, name):
        return symbols[f'U_${UNITS[unit].upper()}_$$_{name.upper()}']

    return cpu, stop, entries, address


def run_telemetry(model, samples, fpscr):
    cpu, stop, entries, address = model
    alias_base = 0x22000000
    alias_size = TARGET.ram_bytes*32
    cpu.mem_map(alias_base,alias_size)

    def bit_read(uc,access,alias,size,value,user):
        byte, bit = divmod((alias-alias_base)//4,8)
        assert size == 4 and alias%4 == 0
        flag = (uc.mem_read(TARGET.ram_base+byte,1)[0] >> bit) & 1
        uc.mem_write(alias,struct.pack('<I',flag))

    cpu.hook_add(UC_HOOK_MEM_READ,bit_read,begin=alias_base,end=alias_base+alias_size-1)
    fp_stub = 0x30000000
    cpu.mem_map(fp_stub,0x1000)
    cpu.mem_write(fp_stub,bytes.fromhex('e1ee100a7047'))  # vmsr FPSCR,r0; bx lr
    initial = bytes(cpu.mem_read(TARGET.ram_base,TARGET.ram_bytes))
    expected_sp = cpu.reg_read(UC_ARM_REG_SP)
    outputs = []

    def write(unit,name,fmt,value):
        cpu.mem_write(address(unit,name),struct.pack('<'+fmt,value))

    def read(unit,name,fmt):
        return struct.unpack('<'+fmt,cpu.mem_read(address(unit,name),struct.calcsize(fmt)))[0]

    def call(unit):
        cpu.reg_write(UC_ARM_REG_LR,stop|1)
        cpu.emu_start(entries[unit]|1,0,count=20000)
        assert cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == expected_sp

    for raw, axes, sums in samples:
        cpu.mem_write(TARGET.ram_base,initial)
        cpu.reg_write(UC_ARM_REG_R0,fpscr)
        cpu.reg_write(UC_ARM_REG_LR,stop|1)
        cpu.emu_start(fp_stub|1,0,count=3)
        assert cpu.reg_read(UC_ARM_REG_FPSCR) & 0x00C00000 == fpscr
        write('h','state13','B',50)
        write('h','stateUI','B',52)
        write('t','Demo','H',2)
        for i,(tag,value) in enumerate(zip(CHANNELS,raw)):
            write('h','HX711ResTmp'+tag,'I',value & ((1 << (24 if i<3 else 25))-1))
            write('h','Tenzo'+tag,'f',0.5)
        call('h')
        assert read('h','state13','B') == read('h','stateUI','B') == 100
        values = [read('h','Tenzo'+tag,'I') for tag in CHANNELS]
        for axis,value,total in zip(AXES,axes,sums):
            write('a','Acc'+axis,'h',value)
            write('a','Acc'+axis+'Sum','i',total)
            write('a','DAcc'+axis+'Sum','f',0.75)
        write('a','Step','H',476)
        for index in range(3):
            call('a')
            assert read('a','Step','H') == 477+index
        outputs.append(values+[read('a','DAcc'+axis,'I') for axis in AXES])
    return outputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    oracle = json.loads((ROOT/'reports/goz-f401-native-debug.json').read_bytes())
    parser.add_argument('--project', type=Path, default=ROOT/oracle['runPath']/'inputs/F401.mppar')
    args = parser.parse_args()
    rng = random.Random(401)
    samples = [
        ([0]*5,[0]*3,[0]*3),
        ([100000]*5,[100,-100,1],[-100,100,0]),
        ([-8388608,8388607,-1,-16777216,16777215],[-32768,32767,0],[100,-100,0]),
        ([1,-1,42,1234567,-7654321],[3,-5,9],[123,-456,150]),
    ]
    samples.extend(([rng.randrange(-8388608,8388608) for _ in range(3)]+
                    [rng.randrange(-16777216,16777216) for _ in range(2)],
                    [rng.randrange(-32768,32768) for _ in AXES],
                    [rng.randrange(-4900000,4900000) for _ in AXES]) for _ in range(32))
    modes = {'nearest':0, 'towardZero':0x00C00000}
    old = {name:run_telemetry(build_native_model(oracle['runs'][0]),samples,fp) for name,fp in modes.items()}
    results = []
    for profile in ('release','debug'):
        out = WORK/profile
        b = apc.build(args.project,[],out,profile,libraries=full.LIBRARIES,fixes=[*full.FIXES,'goz-real32'])
        image = Path(b['elf']).with_suffix('.bin')
        symbols = full.symbols_at(image.with_suffix('.symbols.txt'))
        assert REMOVED.isdisjoint(symbols), REMOVED.intersection(symbols)
        data = image.read_bytes()
        for name,fp in modes.items():
            tests = run_telemetry(build_arm_model(data,symbols),samples,fp)
            assert tests == old[name], next(((i,x,y) for i,(x,y) in enumerate(zip(tests,old[name])) if x!=y),name)
        frames = full.adxl.simulate(data,TARGET,symbols,steps=full.adxl.source_audit())
        startup = full.clock.startup_checks(data,TARGET,symbols)
        results.append({'profile':profile,'flashBytes':b['flashBytes'],'staticRamBytes':b['staticRamBytes'],
                        'sha256':b['sha256'],'telemetryWordsCompared':len(samples)*8*len(modes),
                        'clockCases':list(startup),'adxlFrames':frames['frames']})
        print(profile,'matched mPARM telemetry under both FPSCR modes;',b['flashBytes'],'bytes',flush=True)
    report = {'status':'passed','hardwareAccessed':False,'images':results,
              'nativeBinSha256':oracle['runs'][0]['artifacts']['bin']['sha256'],
              'roundingModes':modes,'removedSymbols':sorted(REMOVED)}
    (ROOT/'reports/goz-f401-real32.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
