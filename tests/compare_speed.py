"""Count executed ARM instructions; this is NOT a cycle/time benchmark.

Identical source, runtime-injected inputs, startup excluded, no hardware writes.
Whole kernels include calls, loops and output copies. Callee counters include
prologue/epilogue and nested work but exclude the caller's BL instruction.
"""
import hashlib
import json
import random
import struct
import subprocess
import zlib

import compare_sizes as sizes
from emulator_version import engine_info
import unicorn
from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS,
                     UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ,
                     UC_PROT_READ, UC_PROT_EXEC)
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_ARM_REG_LR, UC_ARM_REG_PC

ROOT = sizes.ROOT
WORK = ROOT/'build/speed-comparison'
MARKER = 0x600D0006


def find_symbol(symbols, native, name):
    matches = [s['address'] for s in symbols if
               (s['name'] == '_'+name if native else
                s['name'].upper().endswith('_$$_'+name.upper()))]
    assert len(matches) == 1, (name, matches)
    return matches[0]


def measure(out, built, native, inputs, words, *, machine=None):
    symbols = built['symbols']
    def address(name): return find_symbol(symbols, native, name)
    # GNU nm -S does not include zero-sized labels, so use the full symbol file.
    if not native:
        symbols = [{'address':int(p[0],16), 'name':p[2]}
                   for line in (out/'SpeedProbe.symbols.txt').read_text().splitlines()
                   if len(p:=line.split()) == 3]
    crc_names = ['_CalcCRC32'] if native else ['UCRC32_$$_CALCCRC32$BYTE$LONGWORD']
    hex_names = ['_LongWordToHex'] if native else ['MIKROSTRINGS_$$_MIKROLONGWORDTOHEX$LONGWORD$array_of_BYTE']
    def named(names):
        result = [s['address'] for s in symbols if s['name'] in names]
        assert len(result) == 1, (names, result)
        return result[0]
    entries = {'crcKernel':address('BenchCrc'), 'hexKernel':address('BenchHex'),
               'crcRoutine':named(crc_names), 'hexRoutine':named(hex_names)}
    counters = {name:{'calls':0, 'instructions':0, 'dataReads':0, 'dataWrites':0,
                      'dataReadBytes':0, 'dataWriteBytes':0, 'observedStackBytes':0} for name in entries}
    active = {}
    entry_sp = {}
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    regions = machine['regions'] if machine else [(0x08000000,0x10000),(0x20000000,0x2000),
                      (0x40000000,0x30000),(0x50000000,0x10000),(0xE000E000,0x2000)]
    if machine:cpu.ctl_set_cpu_model(machine['cpuModel'])
    for base,size in regions:
        cpu.mem_map(base,size)
    image = (out/'SpeedProbe.bin').read_bytes()
    cpu.mem_write(machine['flashBase'] if machine else 0x08000000,image)
    flash_base,flash_size=regions[0]
    cpu.mem_protect(flash_base,flash_size,UC_PROT_READ|UC_PROT_EXEC)
    for base,size in (machine['ramRegions'] if machine else [(0x20000000,0x2000)]):
        cpu.mem_write(base,b'\xa5'*size)
    sp,reset = struct.unpack('<II',image[:8])
    cpu.reg_write(UC_ARM_REG_SP,sp)
    cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    results = address('Results')
    injected = []
    finished = []

    def instruction(uc, pc, length, user):
        # Stop counting before the first instruction back in the caller.
        for key in list(active):
            if pc == active[key]: del active[key]
        for key,entry in entries.items():
            if pc == entry:
                assert key not in active, 'Unexpected recursive benchmark'
                if key == 'crcKernel':
                    assert not injected
                    uc.mem_write(address('InputBytes'), inputs)
                    uc.mem_write(address('InputWords'), struct.pack('<256I',*words))
                    injected.append(True)
                active[key] = uc.reg_read(UC_ARM_REG_LR) & ~1
                entry_sp[key] = uc.reg_read(UC_ARM_REG_SP)
                counters[key]['calls'] += 1
        current_sp=uc.reg_read(UC_ARM_REG_SP)
        for key in active:
            counters[key]['instructions'] += 1
            counters[key]['observedStackBytes']=max(counters[key]['observedStackBytes'],entry_sp[key]-current_sp)

    def memory(uc, access, addr, length, value, user):
        for key in active:
            op = 'Read' if access == UC_MEM_READ else 'Write'
            counters[key]['data'+op+'s'] += 1
            counters[key]['data'+op+'Bytes'] += length
        if access != UC_MEM_READ and addr == results+4 and value == MARKER:
            assert not active, active
            finished.append(True)
            uc.emu_stop()

    cpu.hook_add(UC_HOOK_CODE,instruction)
    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,memory)
    cpu.emu_start(reset,0,count=2000000)
    assert finished and injected, f'Benchmark did not finish; PC={cpu.reg_read(UC_ARM_REG_PC):#x}'
    actual_crc = struct.unpack('<I',cpu.mem_read(results,4))[0]
    assert actual_crc == zlib.crc32(inputs), (actual_crc,zlib.crc32(inputs))
    output = bytes(cpu.mem_read(address('OutputBytes'),2048))
    assert output == ''.join(f'{word:08X}' for word in words).encode('ascii')
    for key,counter in counters.items():
        assert counter['calls'] == (1 if key.endswith('Kernel') else 256), (key,counter)
    assert bytes(cpu.mem_read(address('HexText'),9)) == f'{words[-1]:08X}'.encode()+b'\0'
    return {'crc32':f'{actual_crc:08X}', 'hexOutputSha256':hashlib.sha256(output).hexdigest(),
            'counters':counters}


def main():
    sizes.WORK = WORK
    compiler = sizes.prepare_native()
    source = ROOT/'tests/fixtures/SpeedProbe.mpas'
    units = [ROOT/'tests/fixtures/legacy/uCRC32.mpas']
    report = {'status':'running', 'hardwareTested':False, 'metric':'executed ARM instructions, not cycles or elapsed time',
              'emulator':'Unicorn '+unicorn.__version__, 'engine':engine_info(), 'iterationsPerKernel':256,
              'counterScope':'entry through return, including nested work; caller BL and startup excluded',
              'memoryMetric':'data access events including stack and literal loads; excludes instruction fetch',
              'profilesDescription':{'mikroPascal':'same flags as compare_sizes.py', 'debug':'FPC -O-', 'release':'FPC -O2'},
              'sourceCommit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
              'probeSha256':sizes.sha(source), 'unitSha256':sizes.sha(units[0]),
              'compilerSha256':{'mikroPascal':sizes.sha(compiler/'mPARM.exe'),
                                'armPascal':sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')},
              'profiles':{}}
    rng = random.Random(20261206)
    datasets = [('zero',bytes(256),[0]*256), ('ones',bytes([255])*256,[0xffffffff]*256),
                ('mixed',bytes(range(256)),[rng.getrandbits(32) for _ in range(256)])]
    report['datasets'] = {label:{'inputBytesSha256':hashlib.sha256(data).hexdigest(),
                                'inputWordsLE32Sha256':hashlib.sha256(struct.pack('<256I',*words)).hexdigest()}
                          for label,data,words in datasets}
    try:
        builds = {'mikroPascal':sizes.build_native(compiler,source,units,1,MARKER)}
        for profile in ['debug','release']:
            builds[profile] = sizes.build_fpc(source,units,profile,1,MARKER)
        for profile,built in builds.items():
            row = {'flashBinBytes':built['flashBinBytes'],'sha256':built['sha256'],'datasets':{}}
            if profile != 'mikroPascal':
                row.update(rtlProfile=built['rtlProfile'],rtlFingerprint=built['rtlFingerprint'])
            out = WORK/'SpeedProbe'/profile
            for label,inputs,words in datasets:
                row['datasets'][label] = measure(out,built,profile=='mikroPascal',inputs,words)
            report['profiles'][profile] = row
            print(profile,{k:v['instructions'] for k,v in row['datasets']['mixed']['counters'].items()})
        report['status'] = 'passed'
    except Exception as exc:
        report['status'] = 'failed'; report['error'] = str(exc); raise
    finally:
        (ROOT/'reports/code-speed-comparison.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__ == '__main__': main()
