"""Trace DoubleLive's two ShiftValue calls in actual Cortex-M4 machine code."""
import json
import re
import struct
import run_fpv4_mask as mask
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn import arm_const as arm

WORK = mask.ROOT/'build/double-live'
SOURCE = mask.ROOT/'tests/fixtures/DoubleLive.mpas'
NAME = SOURCE.stem
VALUES = (0x400a000000000000, 0xc06381117155aa4d)


def observe(folder, target, bits):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(arm.UC_CPU_ARM_CORTEX_M4)
    for start, size in ((target.flash_base, target.flash_bytes), (target.ram_base, target.ram_bytes),
                        (0xe000e000, 8192)):
        cpu.mem_map(start, size)
    data = (folder/(NAME+'.bin')).read_bytes()
    cpu.mem_write(target.flash_base, data)
    cpu.mem_write(target.ram_base, b'\xa5'*target.ram_bytes)
    symbols = {item[2]: int(item[0], 16)
               for line in (folder/(NAME+'.symbols.txt')).read_text('ascii').splitlines()
               if len(item := line.split()) == 3}
    results, = (v for k, v in symbols.items() if k.endswith('_$$_RESULTS'))
    shift, = (v for k, v in symbols.items() if '_$$_SHIFTVALUE$' in k)
    sp, reset = struct.unpack_from('<II', data)
    cpu.reg_write(arm.UC_ARM_REG_SP, sp)
    cpu.reg_write(arm.UC_ARM_REG_XPSR, 1 << 24)
    calls, done = [], []

    def args(uc, pc, size, user):
        arg = uc.reg_read(arm.UC_ARM_REG_R0) | (uc.reg_read(arm.UC_ARM_REG_R1) << 32)
        calls.append((arg, uc.reg_read(arm.UC_ARM_REG_R2)))

    def finish(uc, access, addr, size, value, user):
        if addr == results+16 and size == 4 and value == 0x600D5132:
            done.append(value)
            uc.emu_stop()

    cpu.hook_add(UC_HOOK_CODE, args, begin=shift, end=shift)
    cpu.hook_add(UC_HOOK_MEM_WRITE, finish)
    cpu.emu_start(reset, 0, count=100000)
    x, = struct.unpack('<d', struct.pack('<Q', bits))
    raw = bytes(cpu.mem_read(results, 16))
    assert done == [0x600D5132]
    assert calls == [(bits, 17)]*2, calls
    assert raw == struct.pack('<d', x+17)*2, raw.hex()
    return dict(arguments=[f'{arg:016x}' for arg, _ in calls], bias=[k for _, k in calls],
                results=[f'{n:016x}' for n in struct.unpack('<QQ', raw)])


def run(cpu, profile, fpu, bits):
    path = SOURCE
    if bits != VALUES[0]:
        path = WORK/'input'/f'{bits:016x}'/SOURCE.name
        path.parent.mkdir(parents=True, exist_ok=True)
        setup = ('System.PLongWord(@XArg)^ := $%08X;\r\n'
                 '  System.PLongWord(System.PtrUInt(@XArg)+4)^ := $%08X;' % (bits & 0xffffffff, bits >> 32))
        path.write_bytes(SOURCE.read_bytes().replace(b'XArg := 3.25;', setup.encode('ascii')))
    out = WORK/'images'/cpu/profile/fpu/f'{bits:016x}'
    built = mask.apc.build(path, [], out, profile, target=cpu, fpu=fpu)
    assert built['compilerSha256'] == built['rtlCompilerSha256']
    assert built['sha256'] == mask.sha(out/(NAME+'.bin'))
    code = (out/(NAME+'.disasm.txt')).read_text('ascii')
    body = code.split('CHECKVALUE$DOUBLE$LONGINT>:')[1].split('\n\n')[0]
    assert len(re.findall(r'\bbl\s+\w+ <[^>]*SHIFTVALUE\$', body)) == 2
    assert 'vmov.f64' not in code and 'vadd.f64' not in code
    assert '<float64_add>' in code and '<int32_to_float64>' in code
    if profile == 'release' and fpu == 'auto':
        before, between, _ = body.split('SHIFTVALUE$')
        assert re.search(r'vstr\s+d\d+, \[sp', before) and re.search(r'vldr\s+d\d+, \[sp', between)
    result = observe(out, mask.get_target(cpu), bits)
    return dict(cpu=cpu, profile=profile, fpu=fpu, source=mask.sha(path), sha256=built['sha256'],
                compiler=built['compilerSha256'], rtl=built['rtlFingerprint'],
                flash=built['flashBytes'], ram=built['staticRamBytes'], **result)


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    rows = [run(cpu, profile, fpu, bits)
            for cpu in mask.TARGETS
            for profile in ('debug', 'release')
            for fpu in (('auto', 'soft') if cpu == 'STM32F401CC' else ('auto',))
            for bits in VALUES]
    assert len(rows) == 24 and len({r['compiler'] for r in rows}) == 1
    data = dict(hardwareTested=False, model='Cortex-M4', rows=rows)
    (WORK/'verified.json').write_bytes((json.dumps(data, indent=2)+'\n').encode('ascii'))


if __name__ == '__main__':
    main()
