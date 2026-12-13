"""Verify the software binary64 exception policy on actual Thumb-2 images."""
import hashlib
import json
from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests'), str(ROOT/'tmp/testdeps')]
import apc
from compat.targets import get_target
from compat.rtl import fpv4_square, fpv4_thumb2
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn import arm_const as arm

WORK = ROOT/'build/fpv4-mask'
FIXTURE = ROOT/'tests/fixtures/UnderflowProbe.mpas'
THUMB = ROOT/'fpc-arm/source/rtl/arm/thumb2.inc'
TARGETS = ('STM32F401CC', 'STM32F401RC', 'STM32F401RE', 'STM32F405RG', 'STM32F407VG')
# (input, expression, expected FPC runtime error)
CASES = {'underflow': (-1e-310, 'X / 2.0', 0), 'overflow': (1e300, 'X * 10000000000.0', 205),
         'zero': (1.0, 'X / Y', 208), 'invalid': (0.0, 'X / Y', 207)}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source(case):
    if case == 'underflow':
        return FIXTURE
    value, expr, _ = CASES[case]
    lo, hi = struct.unpack('<II', struct.pack('<d', value))
    data = FIXTURE.read_bytes().replace(b'8B70E62B', f'{lo:08X}'.encode())
    data = data.replace(b'80001268', f'{hi:08X}'.encode())
    data = data.replace(b'Y := X / 2.0;', b'Y := 0.0;' + b'\r\n  Y := ' + expr.encode() + b';')
    path = WORK/'inputs'/case/FIXTURE.name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def observe(out, target):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(arm.UC_CPU_ARM_CORTEX_M4)
    for addr, length in ((target.flash_base, target.flash_bytes), (target.ram_base, target.ram_bytes),
                         (0xe000e000, 8192)):
        cpu.mem_map(addr, length)
    cpu.mem_write(target.ram_base, b'\xa5'*target.ram_bytes)
    data = (out/'UnderflowProbe.bin').read_bytes()
    cpu.mem_write(target.flash_base, data)
    symbols = {parts[2]: int(parts[0], 16)
               for line in (out/'UnderflowProbe.symbols.txt').read_text('ascii').splitlines()
               if len(parts := line.split()) == 3}
    sp, reset = struct.unpack_from('<II', data)
    cpu.reg_write(arm.UC_ARM_REG_SP, sp)
    cpu.reg_write(arm.UC_ARM_REG_XPSR, 1 << 24)
    result = next(v for k, v in symbols.items() if k.endswith('_$$_RESULTS'))
    # FPC embedded threadvar descriptor has a 4-byte offset before the static instance.
    mask = symbols['U_$SYSTEM_$$_SOFTFLOAT_EXCEPTION_MASK']+4
    error = symbols['TC_$SYSTEM_$$_ERRORCODE']
    entry = symbols['SYSTEM_$$_FLOAT_RAISE$TFPUEXCEPTIONMASK']
    raised, markers = [], []

    def word(address):
        return struct.unpack('<I', cpu.mem_read(address, 4))[0]

    def capture(uc, pc, size, user):
        raised.append((uc.reg_read(arm.UC_ARM_REG_R0), word(mask)))

    def finish(uc, access, addr, size, value, user):
        if addr == result+8 and size == 4 and value == 0x600D5132:
            markers.append(value)
            uc.emu_stop()

    cpu.hook_add(UC_HOOK_CODE, capture, begin=entry, end=entry)
    cpu.hook_add(UC_HOOK_MEM_WRITE, finish)
    cpu.emu_start(reset, symbols['_haltproc'], count=100000)
    halted = cpu.reg_read(arm.UC_ARM_REG_PC) == symbols['_haltproc']
    assert bool(markers) != halted and len(markers) <= 1
    assert raised and all(m == word(mask) for _, m in raised)
    bits, = struct.unpack('<Q', cpu.mem_read(result, 8))
    return dict(mask=word(mask), raised=[n for n, _ in raised], error=word(error),
                halted=halted, binary64=f'{bits:016x}' if markers else None)


def run(cpu, profile, fpu, case):
    target = get_target(cpu)
    out = WORK/'images'/cpu/profile/fpu/case
    built = apc.build(source(case), [], out, profile, target=cpu, fpu=fpu)
    assert sha(out/'UnderflowProbe.bin') == built['sha256']
    code = (out/'UnderflowProbe.disasm.txt').read_text('ascii')
    assert re.search(r'\bbl\s+\w+ <float64_(mul|div)>', code)
    assert 'vmul.f64' not in code and 'vdiv.f64' not in code
    if fpu == 'auto':
        overlay = ROOT/'build/compat-rtl'/built['rtlFingerprint'][:16]/'fpv4/thumb2.inc'
        assert overlay.read_bytes() == fpv4_square(fpv4_thumb2(THUMB.read_bytes()))
        startup = code.split('<SYSTEM_$$_SYSINITFPU>:', 1)[1].split('\n\n', 1)[0]
        assert '#50' in startup and '0xf00000' in startup
    measured = observe(out, target)
    expected = CASES[case][2]
    assert measured['mask'] == 0x32 and measured['error'] == expected, (case, measured)
    assert measured['halted'] == bool(expected)
    flags = {'underflow': 16, 'overflow': 40, 'invalid': 1, 'zero': 4}
    assert measured['raised'] == [flags[case]], (case, measured)
    if not expected:
        assert measured['binary64'] == f"{struct.unpack('<Q', struct.pack('<d', -1e-310/2))[0]:016x}"
    return dict(cpu=cpu, profile=profile, fpu=fpu, case=case, sha256=built['sha256'],
                flash=built['flashBytes'], ram=built['staticRamBytes'],
                compiler=built['compilerSha256'], fingerprint=built['rtlFingerprint'], **measured)


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    input_hash = sha(THUMB)
    rows = []
    for cpu in TARGETS:
        for profile in ('debug', 'release'):
            for fpu in (('auto', 'soft') if cpu == TARGETS[0] else ('auto',)):
                for case in (CASES if cpu == TARGETS[0] else ['underflow']):
                    print(cpu, profile, fpu, case, flush=True)
                    rows.append(run(cpu, profile, fpu, case))
    assert input_hash == sha(THUMB)
    evidence = dict(thumb2=input_hash, fixture=sha(FIXTURE), hardwareTested=False, rows=rows)
    (WORK/'verified.json').write_bytes((json.dumps(evidence, indent=2)+'\n').encode('ascii'))


if __name__ == '__main__':
    main()
