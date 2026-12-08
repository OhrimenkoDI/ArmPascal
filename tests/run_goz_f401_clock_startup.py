"""Verify the explicit HSE25 startup profile on F401 Thumb images."""

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import struct
import subprocess

import apc
from compat.targets import TARGETS
from emulator_version import engine_info
import run_dma_config as config
import run_goz_f401_soft_i2c as goz
from run_systick_legacy import sha
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP


ROOT = apc.ROOT
WORK = ROOT/'build/goz-f401-hse25'
REPORT = ROOT/'reports/goz-f401-hse25-validation.json'
PROFILE = 'clock-hse25-f401'
RCC_CR, RCC_PLL, RCC_CFGR = 0x40023800, 0x40023804, 0x40023808
RCC_APB1ENR, PWR_CR, PWR_CSR, FLASH_ACR = 0x40023840, 0x40007000, 0x40007004, 0x40023C00
POLL_LIMIT = 262144


def startup_trace(failure=None):
    trace = []

    def read(address, value):
        trace.append(('read', address, value, 1))

    def write(address, value):
        trace.append(('write', address, value, 1))

    def confirm(phase, address, before, after):
        trace.append(('read', address, before, POLL_LIMIT if failure == phase else 2))
        if failure == phase:
            return False
        read(address, after)
        return True

    read(RCC_CR, 0x01000083 if failure == 'already-active' else 0x83)
    read(RCC_CFGR, 0)
    if failure == 'already-active':
        return trace
    read(RCC_APB1ENR, 1 << 14)
    write(RCC_APB1ENR, 0x10004000)
    if not confirm('pwr-gate', RCC_APB1ENR, 0x4000, 0x10004000):
        return trace
    read(PWR_CR, 0x4100)
    write(PWR_CR, 0x8100)
    if not confirm('voltage-write', PWR_CR, 0x4100, 0x8100):
        return trace
    read(FLASH_ACR, 0x301)
    write(FLASH_ACR, 0x205)
    if not confirm('flash', FLASH_ACR, 0x301, 0x205):
        return trace
    write(RCC_CFGR, 0x1000)
    if not confirm('prescalers', RCC_CFGR, 0, 0x1000):
        return trace
    read(RCC_PLL, 0x24003010)
    write(RCC_PLL, 0x27415419)
    if not confirm('pll-write', RCC_PLL, 0x24003010, 0x27415419):
        return trace
    write(RCC_CR, 0x00010083)
    if not confirm('hse', RCC_CR, 0x00010083, 0x00030083):
        return trace
    write(RCC_CR, 0x01010083)
    if not confirm('pll', RCC_CR, 0x01030083, 0x03030083):
        return trace
    if not confirm('voltage-ready', PWR_CSR, 0, 0x4000):
        return trace
    write(RCC_CFGR, 0x1002)
    confirm('sysclk', RCC_CFGR, 0x1002, 0x100A)
    return trace


def run_startup(data, target, symbols, failure=None):
    model = goz.native.machine(target)
    cpu = goz.Uc(goz.UC_ARCH_ARM, goz.UC_MODE_THUMB | goz.UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(model['cpuModel'])
    for base, size in model['regions']:
        cpu.mem_map(base, size)
    for base, size in model['ramRegions']:
        cpu.mem_write(base, b'\xA5'*size)
    cpu.mem_write(target.flash_base, data)
    cpu.mem_protect(target.flash_base, target.flash_bytes, goz.UC_PROT_READ | goz.UC_PROT_EXEC)
    stack, reset = struct.unpack_from('<II', data)
    cpu.reg_write(goz.UC_ARM_REG_SP, stack)
    cpu.reg_write(goz.UC_ARM_REG_XPSR, 1 << 24)

    trace = startup_trace(failure)
    step = done = 0
    unit_init_return = None
    reached = []

    def mmio(uc, access, address, size, value, user):
        nonlocal step, done
        assert step < len(trace), ('MMIO after startup', hex(address))
        operation, expected_address, expected_value, repeat = trace[step]
        assert (address, size) == (expected_address, 4), (step, trace[step], hex(address), size)
        if operation == 'read':
            assert access == UC_MEM_READ, (step, trace[step])
            if done == 0:
                uc.mem_write(address, struct.pack('<I', expected_value))
        else:
            assert access != UC_MEM_READ and value == expected_value, (step, trace[step], hex(value))
        done += 1
        if done == repeat:
            step += 1
            done = 0

    def code(uc, pc, width, user):
        nonlocal unit_init_return
        if pc == symbols['fpc_initializeunits']:
            unit_init_return = uc.reg_read(UC_ARM_REG_LR) & ~1
        elif pc == unit_init_return:
            reached.append('unit-initializations-complete')
            uc.emu_stop()
        elif pc == symbols['_haltproc']:
            reached.append('halt')
            uc.emu_stop()

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, mmio, begin=0x40000000, end=0x5FFFFFFF)
    cpu.hook_add(goz.UC_HOOK_CODE, code)
    cpu.emu_start(reset, 0, count=5000000)
    assert (step, done) == (len(trace), 0), (step, done, len(trace))
    expected_exit = 'halt' if failure else 'unit-initializations-complete'
    assert reached == [expected_exit], reached
    rates = {}
    if not failure:
        cfgr, pll = (struct.unpack('<I', cpu.mem_read(addr, 4))[0] for addr in (RCC_CFGR, RCC_PLL))
        assert (cfgr, pll) == (0x100A, 0x27415419)
        vco = 25000000 * ((pll >> 6) & 511) // (pll & 63)
        sysclk = vco // (2 * (((pll >> 16) & 3) + 1))
        rates = {'hclkHz': sysclk, 'pclk1Hz': sysclk//2, 'pclk2Hz': sysclk,
                 'tim2Hz': sysclk, 'pllqHz': vco//((pll >> 24) & 15)}
        assert list(rates.values()) == [84000000, 42000000, 84000000, 84000000, 48000000]
        # Use the same decoder that UART1 and Delay call, with the startup's HSE setting.
        trace.extend([('read', RCC_CFGR, cfgr, 1), ('read', RCC_PLL, pll, 1)])
        scratch = cpu.reg_read(UC_ARM_REG_SP) - 8
        cpu.reg_write(UC_ARM_REG_SP, scratch)
        cpu.reg_write(UC_ARM_REG_R0, scratch)
        cpu.reg_write(UC_ARM_REG_R1, scratch+4)
        cpu.reg_write(UC_ARM_REG_LR, unit_init_return | 1)
        decoder = symbols['MIKROCLOCKF401_$$_APCREADF401CLOCK$LONGWORD$LONGWORD']
        cpu.emu_start(decoder | 1, 0, count=5000)
        assert reached == [expected_exit]*2 and (step, done) == (len(trace), 0)
        assert struct.unpack('<II', cpu.mem_read(scratch, 8)) == (sysclk, sysclk)
    return {'stoppedAt': expected_exit, 'mmio': trace, 'nominalClockRates': rates}


def startup_checks(data, target, symbols):
    assert 'MIKROCLOCKHSE25F401_$$_COMPLETESWITCH' in symbols
    address = symbols['MIKROCLOCKHSE25F401_$$_COMPLETESWITCH'] - target.flash_base
    assert data[address:address+8] == bytes.fromhex('bff34f8fbff36f8f')  # DSB; ISB
    cases = (None, 'already-active', 'pwr-gate', 'voltage-write', 'flash', 'prescalers',
             'pll-write', 'hse', 'pll', 'voltage-ready', 'sysclk')
    return {case or 'success': run_startup(data, target, symbols, case) for case in cases}


def decoder_checks():
    name = 'ClockRatesProbe'
    source = config.write(WORK/'probe'/f'{name}.mpas', f'''program {name};
var Results: array[0..4] of DWord;
begin
  APCReadF401Clock(Results[0], Results[1]);
  APCSetF401HseFrequency(25000000);
  APCReadF401Clock(Results[2], Results[3]);
  Results[4]:=$600D0099; while true do;
end.
''')
    cases = [
        ('hsi', 0x1002, None, [16000000]*4),
        ('hse-half', 0x8084, None, [0, 0, 12500000, 6250000]),
        ('hse-pll', 0x100A, 0x27415419, [0, 0, 84000000, 84000000]),
        ('hse-pll-dividers', 0x908A, 0x27415419, [0, 0, 42000000, 21000000]),
        ('hse-pll-input-out-of-range', 0x100A, 0x27415408, [0]*4),
        ('hse-pll-n-below-minimum', 0x100A, 0x27412FD9, [0]*4),
        ('hse-pll-vco-over-limit', 0x100A, 0x2741680D, [0]*4),
        ('hse-pll-sysclk-over-limit', 0x100A, 0x27405419, [0]*4),
        ('reserved-sws', 0xC, None, [0]*4),
    ]
    report = []
    for target in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
        for profile in ('debug', 'release'):
            out = WORK/'probe-out'/target/profile
            build = apc.build(source, [], out, profile, target=target, libraries=['clock-f401'])
            results = {}
            for case, cfgr, pll, expected in cases:
                reads = [('read', RCC_CFGR, 4, cfgr)]
                if pll is not None:
                    reads.append(('read', RCC_PLL, 4, pll))
                values, execution = config.observe(out, TARGETS[target], reads*2, image_name=name, result_count=4)
                assert values == expected, (case, expected, values)
                results[case] = {'values': values, 'mmio': reads*2, 'execution': execution}
            report.append({'target': target, 'profile': profile, 'binSha256': build['sha256'],
                           'disasmSha256': sha(out/f'{name}.disasm.txt'), 'cases': results})
    return report


def native_clock():
    inventory = json.loads((goz.LISTING.parents[1]/'manifest.json').read_bytes())['files']
    entry, = [item for item in inventory if ROOT/item['snapshot'] == goz.LISTING]
    assert sha(goz.LISTING) == entry['sha256']
    listing = goz.LISTING.read_text(encoding='cp1251')
    start = listing.index('__Lib_System_4XX_InitialSetUpRCCRCC2:')
    end = listing.index('; end of __Lib_System_4XX_InitialSetUpRCCRCC2', start)
    rows = re.findall(r'^0x([0-9A-F]{4})\s+0x([0-9A-F]{4,8})\s', listing[start:end], re.M)
    data = bytearray()
    base = int(rows[0][0], 16)
    for address, word in rows:
        assert int(address, 16) == base + len(data), (address, len(data))
        for offset in range(0, len(word), 4):
            data.extend(struct.pack('<H', int(word[offset:offset+4], 16)))
    assert base == 0x4200 and len(data) == 0x364
    raw = WORK/'native-clock.bin'
    raw.write_bytes(data)
    gnu = Path(apc.backend().tools({'root': ROOT})['armGnuBin'])
    binary = subprocess.run([str(gnu/'arm-none-eabi-objdump.exe'), '-D', '-b', 'binary', '-m',
                             'arm', '-M', 'force-thumb', f'--adjust-vma={base}', str(raw)],
                            check=True, capture_output=True).stdout
    dump = WORK/'native-clock.disasm.txt'
    dump.write_bytes(binary)
    asm = binary.decode('ascii')
    for address, instruction in ((0x420A, r'ldr\s+r3, \[pc, #588\]'),
                                 (0x44B8, r'str\s+r4, \[r0, #0\]'),
                                 (0x44BA, r'ldr\s+r0, \[pc, #156\]'),
                                 (0x44BC, r'str\s+r3, \[r0, #0\]'),
                                 (0x44F4, r'and\.w\s+r0, r0, #131072\b'),
                                 (0x450E, r'orr\.w\s+r1, r0, #16777216\b'),
                                 (0x451E, r'and\.w\s+r0, r0, #33554432\b'),
                                 (0x4530, r'and\.w\s+r1, r0, #12\b')):
        assert re.search(rf'^\s*{address:x}:[^\n]*\b{instruction}', asm, re.M), hex(address)
    assert struct.unpack_from('<5I', data, 0x4450-base) == (0x05010080, 0x07415419, 0x1002, 3, 84000)
    assert struct.unpack_from('<II', data, 0x4554-base) == (RCC_PLL, RCC_CFGR)
    return {'listingSha256': sha(goz.LISTING), 'reconstructedBytes': len(data),
            'reconstructedBinSha256': sha(raw), 'disasmSha256': sha(dump),
            'configWriteAddress': '0x44BC', 'pllEnableAddress': '0x4514',
            'pllReadyTestAddress': '0x451E', 'swsTestAddress': '0x4530'}


def main():
    tracked = [Path(__file__), ROOT/'tests/run_goz_f401_soft_i2c.py', ROOT/'compat/libraries.py',
               ROOT/'libraries/stm32/MikroClockF401.pas', ROOT/'libraries/stm32/MikroClockHse25F401.pas']
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(),
              'hardwareAccessed': False, 'profileLibrary': PROFILE, 'inputHashes': {},
              'sourceHashes': {path.relative_to(ROOT).as_posix(): sha(path) for path in tracked},
              'compilerSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'), 'emulator': engine_info()}
    try:
        goz.serial.verify_snapshot(goz.SNAPSHOT)
        report['nativeClock'] = native_clock()
        report['decoderImages'] = decoder_checks()
        goz.project_builds(report, work=WORK/'project', libraries=[*goz.LIBRARIES, PROFILE], startup_check=startup_checks)
        goz.serial.verify_snapshot(goz.SNAPSHOT)
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', failure=repr(exc))
        raise
    finally:
        REPORT.write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print(len(report['decoderImages']), 'decoder images and', len(report['images']), 'full startup images passed')


if __name__ == '__main__':
    main()
