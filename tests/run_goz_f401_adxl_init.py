"""Exercise the existing GozStend software-I2C program on real Thumb code."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess

from compat.frontend import tokenize
from compat.project import read_source
from emulator_version import engine_info
import run_dma_config as config
import run_goz_f401_adxl_id as diagnostic
import run_goz_f401_soft_i2c as goz
from run_systick_legacy import sha
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR


ROOT = goz.ROOT
WORK = ROOT/'build/goz-f401-adxl-init'
ORIGINAL = goz.SNAPSHOT/'uADXL345Soft.mpas'
DELAY = diagnostic.delay


def source_audit():
    source, _ = read_source(ORIGINAL)
    program = read_source(goz.SNAPSHOT/'F401.mpas')[0]
    keys = [t.text.lower() for t in tokenize(source) if t.kind not in ('comment', 'space')]
    table_start = keys.index('carprog')
    start = keys.index('(', table_start)
    end = keys.index(')', start)
    steps = [key for key in keys[start+1:end] if key != ',']
    assert len(steps) == 475 and steps[0] == 'cinit'
    assert 'adxl34sottinit ( ) ;' in ' '.join(t.text.lower() for t in tokenize(program)
                                            if t.kind not in ('comment', 'space'))
    calls = {}
    for path in goz.SNAPSHOT.glob('*.mpas'):
        if path.name.startswith('-'):
            continue
        text, _ = read_source(path)
        active = ' '.join(t.text.lower() for t in tokenize(text) if t.kind not in ('comment', 'space'))
        count = len(re.findall(r'(?<!procedure )\badxl34realtime1\s*\(', active))
        if count:
            calls[path.name] = count
    assert not calls, calls
    return steps


def decode_bytes(steps):
    def decode(start, end):
        codes = steps[start:end]
        assert len(codes) % 27 == 0
        data = []
        for offset in range(0, len(codes), 27):
            bits = codes[offset:offset+27:3]
            assert bits[-1] == 'csend1' and set(bits) <= {'csend0', 'csend1'}
            assert codes[offset+1:offset+27:3] == ['csenddo']*9
            assert codes[offset+2:offset+27:3] == ['csendnx']*9
            data.append(sum((bit == 'csend1') << (7-i) for i, bit in enumerate(bits[:8])))
        return data

    frames = {'init': decode(4, 220), 'readPointer': decode(226, 280), 'readAddress': decode(283, 310)}
    assert frames == {'init': [0xA6, 0x2C, 0x0D, 0x08, 0, 0, 0x02, 0x0B],
                      'readPointer': [0xA6, 0x32], 'readAddress': [0xA7]}
    return frames


def native_audit():
    listing = goz.LISTING.read_text(encoding='cp1251')
    start = listing.index('_ADXL34SottInit:')
    end = listing.index('; end of _ADXL34SottInit', start)
    rows = re.findall(r'^0x([0-9A-F]{4})\s+0x([0-9A-F]{4,8})\s', listing[start:end], re.M)
    base = int(rows[0][0], 16)
    data = bytearray()
    for address, word in rows:
        assert int(address, 16) == base + len(data)
        for offset in range(0, len(word), 4):
            data.extend(struct.pack('<H', int(word[offset:offset+4], 16)))
    assert base == 0x3D48 and len(data) == 368
    raw = WORK/'native-adxl-init.bin'
    raw.write_bytes(data)
    gnu = Path(goz.apc.backend().tools({'root': ROOT})['armGnuBin'])
    output = subprocess.check_output([str(gnu/'arm-none-eabi-objdump.exe'), '-D', '-b', 'binary', '-m',
                                      'arm', '-M', 'force-thumb', f'--adjust-vma={base}', str(raw)])
    dump = WORK/'native-adxl-init.disasm.txt'
    dump.write_bytes(output)
    asm = output.decode('ascii')
    for address, instruction in ((0x3D5C, r'strh\s+r1, \[r0, #0\]'),
                                 (0x3D62, r'ldrh\s+r1, \[r0, #0\]'),
                                 (0x3E6E, r'adds\s+r4, r4, #1'),
                                 (0x3E72, r'b\.n\s+0x3d60\b')):
        assert re.search(rf'^\s*{address:x}:[^\n]*\b{instruction}', asm, re.M), hex(address)
    assert struct.unpack_from('<I', data, 0x3E84-base) == (0x20000342,)
    return {'listingSha256': sha(goz.LISTING), 'binSha256': sha(raw), 'disasmSha256': sha(dump),
            'initStepAddress': '0x3D5C', 'readStepAddress': '0x3D62', 'loopCounterIncrementAddress': '0x3E6E'}


def expected_io(steps, samples):
    sda_out, scl_out, sda_in = diagnostic.SDA_OUT, diagnostic.SCL_OUT, diagnostic.SDA_IN
    ops = {'cinit': [(scl_out, 1), (sda_out, 1)], 'cstart1': [(scl_out, 1)], 'cstart2': [(sda_out, 0)],
           'cstart3': [(scl_out, 0)], 'cfinish1': [(sda_out, 0)], 'cfinish2': [(scl_out, 1)],
           'cfinish3': [(sda_out, 1)], 'csend0': [(sda_out, 0)], 'csend1': [(sda_out, 1)],
           'csenddo': [(scl_out, 1)], 'csendnx': [(scl_out, 0)],
           **{key: [(scl_out, 0)] for key in ('creadx', 'cready', 'creadz')}}
    visits = []
    for step in steps:
        if step == 'creadnx':
            visits.append(('read', sda_in, next(samples)))
            visits.append(('write', scl_out, 0))
        else:
            visits.extend(('write', address, value) for address, value in ops[step])
    return visits


def prepare_image(data, target, *, flash_base, stop_before, prepare_mmio=None):
    cpu = goz.Uc(goz.UC_ARCH_ARM, goz.UC_MODE_THUMB | goz.UC_MODE_MCLASS)
    machine = goz.native.machine(target)
    cpu.ctl_set_cpu_model(machine['cpuModel'])
    for base, size in machine['regions']:
        cpu.mem_map(base, size)
    if flash_base != target.flash_base:
        cpu.mem_map(flash_base, target.flash_bytes)
    cpu.mem_map(0x42000000, 0x01000000)
    cpu.mem_map(0xE0001000, 0x1000)
    cpu.mem_write(flash_base, data)
    cpu.mem_protect(flash_base, target.flash_bytes, goz.UC_PROT_READ | goz.UC_PROT_EXEC)
    stack, reset = struct.unpack_from('<II', data)
    cpu.reg_write(goz.UC_ARM_REG_SP, stack)
    cpu.reg_write(goz.UC_ARM_REG_XPSR, 1 << 24)
    at_main = []

    def stop(uc, pc, width, user):
        at_main.append(pc)
        uc.emu_stop()

    cpu.hook_add(goz.UC_HOOK_CODE, stop, begin=stop_before, end=stop_before)
    if prepare_mmio is not None:
        prepare_mmio(cpu)
    cpu.emu_start(reset, -1, count=200000)
    assert at_main == [stop_before]
    return cpu, at_main


def replay_controller(cpu, returns, *, steps, entry, delay_entry, init, tick, step, axis_addresses, native=False):
    first_bytes = bytes.fromhex('0080ffff3412')
    second_bytes = bytes.fromhex('0100feff0180')
    first_samples, second_samples = [[(value >> bit) & 1 for value in group for bit in range(7, -1, -1)]
                                     for group in (first_bytes, second_bytes)]
    input_queue = iter(first_samples + second_samples)
    trace = []
    enabled_with_low_latch = False
    latches = {'sda': 0, 'scl': 0}
    counter_reads = 0
    delay_calls = 0

    def bus(uc, access, addr, width, value, user):
        assert width == 4
        if addr == diagnostic.SDA_IN:
            assert access == UC_MEM_READ
            bit = next(input_queue)
            trace.append(('read', addr, bit))
            uc.mem_write(addr, struct.pack('<I', bit))
        else:
            latch = {diagnostic.SDA_OUT: 'sda', diagnostic.SCL_OUT: 'scl'}[addr]
            assert access != UC_MEM_READ and value in (0, 1)
            trace.append(('write', addr, value))
            latches[latch] = value

    def gpio_mode(uc, access, addr, width, value, user):
        nonlocal enabled_with_low_latch
        for shift, latch in [(8, 'sda'), (10, 'scl')]:
            if value >> shift & 3 == 1 and latches[latch] == 0:
                enabled_with_low_latch = True

    def cycles(uc, access, addr, width, value, user):
        nonlocal counter_reads
        uc.mem_write(addr, struct.pack('<I', counter_reads*16001))
        counter_reads += 1

    def at_delay(uc, pc, width, user):
        nonlocal delay_calls
        delay_calls += 1

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, bus, begin=0x42000000, end=0x42FFFFFF)
    cpu.hook_add(UC_HOOK_MEM_WRITE, gpio_mode, begin=diagnostic.GPIOA, end=diagnostic.GPIOA+3)
    cpu.hook_add(UC_HOOK_MEM_READ, cycles, begin=DELAY.COUNT, end=DELAY.COUNT+3)
    cpu.hook_add(goz.UC_HOOK_CODE, at_delay, begin=delay_entry, end=delay_entry)

    def call(address, limit=600000):
        cpu.reg_write(UC_ARM_REG_LR, entry | 1)
        cpu.emu_start(address | 1, -1, count=limit)

    def current_step():
        return struct.unpack('<H', cpu.mem_read(step, 2))[0]

    def axes():
        return [struct.unpack('<h', cpu.mem_read(address, 2))[0] for address in axis_addresses]

    call(init, 32_000_000 if native else 600_000)
    assert returns == [entry, entry]
    assert current_step() == 0
    assert trace == expected_io(steps[:1]*len(steps), iter(()))
    expected_reads = 0 if native else 950
    assert delay_calls == 475 and counter_reads == expected_reads and enabled_with_low_latch
    assert latches == {'sda': 1, 'scl': 1}
    gpio_fields = {}
    for name, offset, mask, expected in (('mode', 0x00, 0xF00, 0x500), ('type', 0x04, 0x30, 0x30),
                                         ('speed', 0x08, 0xF00, 0xF00), ('pull', 0x0C, 0xF00, 0x500)):
        value, = struct.unpack('<I', cpu.mem_read(diagnostic.GPIOA+offset, 4))
        assert value & mask == expected, (name, value)
        gpio_fields[name] = value & mask
    startup = {'stepAfterInit': 0, 'outputModeWithLowLatch': enabled_with_low_latch, 'counterReads': counter_reads,
               'delayCalls': delay_calls, 'sdaSamples': 0, 'gpioBitWrites': len(trace), 'gpioFields': gpio_fields}
    frames = []
    for start_step, samples, values in ((0, first_samples, [-32768, -1, 0x1234]), (224, second_samples, [1, -2, -32767])):
        assert current_step() == start_step
        trace.clear()
        for expected_step in range(start_step+1, 476):
            call(tick)
            assert current_step() == expected_step
        assert axes() == values, axes()
        assert trace == expected_io(steps[start_step:], iter(samples))
        assert latches == {'sda': 1, 'scl': 1}
        frames.append({'firstStep': start_step, 'lastStep': current_step(), 'gpioEvents': len(trace),
                       'sampledBytes': (first_bytes if start_step == 0 else second_bytes).hex(), 'axes': values,
                       'gpioTraceSha256': hashlib.sha256(json.dumps(trace).encode('ascii')).hexdigest()})
        trace.clear()
        for _ in range(6):
            call(tick)
        assert current_step() == 224 and not trace
    assert counter_reads == expected_reads and delay_calls == 475
    assert len(returns) == 2 + 475 + 251 + 12
    return {'startup': startup, 'frames': frames, 'filterStepsPerCycle': 6, 'restartStep': 224}


def simulate(data, target, symbols, *, steps):
    main = symbols['PASCALMAIN']
    cpu, returns = prepare_image(data, target, flash_base=target.flash_base, stop_before=main)
    return replay_controller(
        cpu, returns, steps=steps, entry=main, delay_entry=symbols['MIKRODELAYF401_$$_DELAY_1MS'],
        init=symbols['UADXL345SOFT_$$_ADXL34SOTTINIT'], tick=symbols['UADXL345SOFT_$$_ADXL34REALTIME'],
        step=symbols['U_$UADXL345SOFT_$$_STEP'],
        axis_addresses=[symbols[f'U_$UADXL345SOFT_$$_ACC{axis}'] for axis in 'XYZ'])


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    goz.serial.verify_snapshot(goz.SNAPSHOT)
    steps = source_audit()
    inventory = json.loads((goz.LISTING.parents[1]/'manifest.json').read_bytes())['files']
    listing, = [item for item in inventory if ROOT/item['snapshot'] == goz.LISTING]
    assert sha(goz.LISTING) == listing['sha256']
    report = {'createdUtc': datetime.now(timezone.utc).isoformat(), 'hardwareAccessed': False,
              'emulator': engine_info(), 'native': native_audit(), 'tableFrames': decode_bytes(steps),
              'originalSha256': sha(ORIGINAL), 'inputHashes': {},
              'scriptSha256': sha(Path(__file__))}
    goz.project_builds(report, work=WORK/'original',
                       startup_check=lambda data, target, symbols: simulate(data, target, symbols, steps=steps))
    goz.serial.verify_snapshot(goz.SNAPSHOT)
    (ROOT/'reports/goz-f401-adxl-init.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print('Original PA4/PA5 software-I2C replay passed in Debug and Release')


if __name__ == '__main__':
    main()
