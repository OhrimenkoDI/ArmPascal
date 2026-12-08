"""Compare complete GozStend TIM3 routines against the prior ARM Pascal image."""

import argparse
import hashlib
import json
from pathlib import Path
import struct

import apc
import run_dma1_start as dma
import run_goz_f401_full as full
import run_goz_f401_real32 as real32
import run_tim3_registers as registers
from run_systick_legacy import sha
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
                               UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP)


ROOT = full.ROOT
TARGET = full.TARGET
BASELINE = ROOT/'build/goz-f401-real32/fixed'
WORK = ROOT/'build/goz-f401-tim3/verified'
PREFIX = 'UTIM3DMA401_$$_'
VAR_PREFIX = 'U_$'+PREFIX
ROUTINES = {'TIM3DMAINIT', 'SETREGTIMER$LONGWORD', 'SETPWMTIMER$WORD$WORD$WORD$WORD'}
MODES = (0x00320109, 0x00640109, 0x00C80109, 0x012C0109, 0x01900109, 0x01F40109,
         0x104, 0x103, 0x102, 0x108, 0x106, 0x107, 0, 0xFFFFFFFF)
ARGUMENTS = ((0, 300, 2000, 65535), (301, 1999, 2001, 2000), (1, 5, 374, 375))
COMPARES = (0x40000434, 0x40000438, 0x4000043C, 0x40000440)


def trace_timer(data, symbols, *, init_statistics=None):
    stop = symbols['PASCALMAIN']
    cpu, _ = full.adxl.prepare_image(data, TARGET, flash_base=TARGET.flash_base, stop_before=stop)
    expected_sp = cpu.reg_read(UC_ARM_REG_SP)
    buffers = {symbols[VAR_PREFIX+f'ARTIM3CH{channel}']: f'CH{channel}' for channel in range(1, 5)}
    barriers = {address for name, address in symbols.items()
                if name.endswith(('_$$_COMPLETECLOCKENABLE', '_$$_COMPLETEDMA1START'))}
    events = []
    instructions = 0

    def read(address):
        return struct.unpack('<I', cpu.mem_read(address, 4))[0]

    def write(address, value):
        cpu.mem_write(address, struct.pack('<I', value))

    def peripheral(uc, access, address, width, value, user):
        assert width == 4, (hex(address), width)
        if 0x42000000 <= address < 0x44000000:
            register = 0x40000000 + (address-0x42000000)//32
            bit = ((address-0x42000000)//4)%8
            shift = 8*(register%4)+bit
            register &= ~3
            if access == UC_MEM_READ:
                write(address, (read(register) >> shift) & 1)
            else:
                write(register, (read(register) & ~(1 << shift)) | ((value & 1) << shift))
        if access == UC_MEM_READ:
            value = read(address)
        events.append(('read' if access == UC_MEM_READ else 'write', address, buffers.get(value, value)))

    def instruction(uc, address, width, user):
        nonlocal instructions
        instructions += 1
        if address in barriers:
            assert bytes(cpu.mem_read(address, width)) == b'\xbf\xf3\x4f\x8f'
            events.append(('dsb',))
        assert address != symbols['_haltproc'], events[-15:]

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, peripheral, begin=0x40000000, end=0x43FFFFFF)
    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, peripheral, begin=0xE000E100, end=0xE000E17F)
    cpu.hook_add(UC_HOOK_CODE, instruction)

    def call(name, *args):
        for reg, value in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args):
            cpu.reg_write(reg, value)
        cpu.reg_write(UC_ARM_REG_LR, stop | 1)
        cpu.emu_start(symbols[PREFIX+name] | 1, 0, count=20000)
        assert cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == expected_sp, name

    call('TIM3DMAINIT')
    if init_statistics is not None:
        init_statistics['instructions'] = instructions
    assert all(cpu.mem_read(address, 150) == bytes(150) for address in buffers)
    assert read(0x40000400) & 1 and all(read(address) == 0 for address in COMPARES)
    init_trace = events.copy()

    def set_mode(mode):
        write(symbols[VAR_PREFIX+'REGRAB'], mode)
        call('SETREGTIMER$LONGWORD', mode)

    words = ('VARCW0', 'VARCW1', 'GVARW1', 'GVARW2', 'GVARW3', 'GVARW4')
    cases = []
    for previous in MODES:
        for mode in MODES:
            set_mode(previous)
            events.clear()
            set_mode(mode)
            for args in ARGUMENTS:
                call('SETPWMTIMER$WORD$WORD$WORD$WORD', *args)
            state = [bytes(cpu.mem_read(symbols[VAR_PREFIX+name], 2)).hex() for name in words]
            cases.append({'previous': previous, 'mode': mode, 'trace': events.copy(), 'state': state})
    return {'init': init_trace, 'cases': cases}


def compare_images(baseline, project, *, extra_fixes=()):
    oracle = json.loads((ROOT/'reports/goz-f401-real32.json').read_bytes())
    oracle_debug = json.loads((ROOT/'reports/goz-f401-native-debug.json').read_bytes())['runs'][0]
    samples = [([0]*5, [0]*3, [0]*3), ([-8388608, 8388607, -1, -16777216, 16777215],
                [-32768, 32767, 0], [100, -100, 0])]
    results = []
    for reference in oracle['images']:
        profile = reference['profile']
        old_image = baseline/profile/'MyProject.bin'
        assert sha(old_image) == reference['sha256'], old_image
        old_symbols = full.symbols_at(old_image.with_suffix('.symbols.txt'))
        old = trace_timer(old_image.read_bytes(), old_symbols)
        out = WORK/profile
        build = apc.build(project, [], out, profile, libraries=full.LIBRARIES,
                          fixes=[*full.FIXES, 'goz-real32', *extra_fixes])
        image = Path(build['elf']).with_suffix('.bin')
        symbols = full.symbols_at(image.with_suffix('.symbols.txt'))
        data = image.read_bytes()
        current = trace_timer(data, symbols)
        assert current['init'] == old['init'], 'TIM3 DMA initialization trace diverged'
        for old_case, new_case in zip(old['cases'], current['cases'], strict=True):
            assert old_case == new_case, (old_case, new_case)

        for mode, fpscr in oracle['roundingModes'].items():
            actual = real32.run_telemetry(real32.build_arm_model(data, symbols), samples, fpscr)
            expected = real32.run_telemetry(real32.build_native_model(oracle_debug), samples, fpscr)
            assert actual == expected, mode
        frames = full.adxl.simulate(data, TARGET, symbols, steps=full.adxl.source_audit())['frames']
        assert frames == reference['adxlFrames']
        clocks = list(full.clock.startup_checks(data, TARGET, symbols))
        assert clocks == reference['clockCases']

        stats = json.loads((out/'build-statistics.json').read_bytes())
        functions = {row['name'].removeprefix(PREFIX): row['instructionBytes'] for row in stats['functions']
                     if row['name'].startswith(PREFIX) and row['name'][len(PREFIX):] in ROUTINES}
        encoded = json.dumps(current, separators=(',', ':')).encode()
        (out/'tim3-trace.json').write_bytes(encoded)
        results.append({'profile': profile, 'beforeFlashBytes': reference['flashBytes'],
                        'flashBytes': build['flashBytes'], 'staticRamBytes': build['staticRamBytes'],
                        'imageSha256': build['sha256'], 'traceSha256': hashlib.sha256(encoded).hexdigest(),
                        'initEvents': len(current['init']), 'matchedTransitions': len(current['cases']),
                        'pulseInputsPerTransition': len(ARGUMENTS), 'functions': functions,
                        'clockCases': clocks, 'adxlFrames': len(frames)})
    return results



def compare_prebuilt(before, after):
    profiles = []
    for profile in ('release', 'debug'):
        traces = []
        metadata = []
        for directory in (before, after):
            image = directory / profile / 'MyProject.bin'
            build = json.loads((image.parent / 'build-result.json').read_bytes())
            assert sha(image) == build['sha256']
            init = {}
            traces.append(trace_timer(image.read_bytes(), full.symbols_at(image.with_suffix('.symbols.txt')),
                                      init_statistics=init))
            metadata.append({'binSha256': build['sha256'], 'disasmSha256': sha(image.with_suffix('.disasm.txt')),
                             'flashBytes': build['flashBytes'], 'staticRamBytes': build['staticRamBytes'],
                             'initInstructions': init['instructions']})
        assert traces[0] == traces[1], profile
        trace_hash = hashlib.sha256(json.dumps(traces[1], separators=(',', ':')).encode()).hexdigest()
        profiles.append({'profile': profile, 'before': metadata[0], 'after': metadata[1],
                         'traceSha256': trace_hash})
        print(profile, metadata[0]['initInstructions'], metadata[1]['initInstructions'], flush=True)
    return {'status': 'passed', 'hardwareAccessed': False, 'profiles': profiles}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    oracle = json.loads((ROOT/'reports/goz-f401-native-debug.json').read_bytes())
    parser.add_argument('--baseline', type=Path, default=BASELINE)
    parser.add_argument('--project', type=Path, default=ROOT/oracle['runPath']/'inputs/F401.mppar')
    parser.add_argument('--compare-built', type=Path, nargs=2, metavar=('BEFORE', 'AFTER'))
    parser.add_argument('--comparison-report', type=Path)
    args = parser.parse_args()
    if args.compare_built:
        result = compare_prebuilt(*args.compare_built)
        if args.comparison_report:
            args.comparison_report.write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')
        return
    direct = {'images': [], 'negative': []}
    register_source = registers.build_input()
    registers.native_check(direct, registers.build_input(native_source=True))
    registers.arm_check(direct, register_source)
    registers.negative(direct)
    startup = {'images': [], 'negative': []}
    dma.arm_check(startup, dma.build_input())
    dma.negative(startup)
    images = compare_images(args.baseline, args.project)
    report = {'status': 'passed', 'hardwareAccessed': False, 'images': images,
              'registerProbeImages': len(direct['images']), 'registerProbeChecks': direct['negative'],
              'dmaProbeScenarios': sum(len(image['checks']) for image in startup['images']),
              'dmaFrontendRejections': startup['negative']}
    (ROOT/'reports/goz-f401-tim3.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print('TIM3 parity, register access and DMA1 safety checks passed.', flush=True)


if __name__ == '__main__':
    main()
