"""Compare TComplex operators and field expressions in linked ARM programs."""
import hashlib
import json
from pathlib import Path
import random
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tmp/testdeps')]
import apc
from compat.rtl import sha
from compat.targets import get_target
from emulator_version import engine_info
from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE,
                     UC_PROT_EXEC, UC_PROT_READ)
from unicorn.arm_const import (UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_XPSR,
                               UC_CPU_ARM_CORTEX_M7, UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC)

WORK = ROOT / 'build/operator-codegen'
PROBE = ROOT / 'tests/fixtures/operator_codegen/ComplexProbe.mpas'
UNIT = ROOT / 'libraries/math/ArmMath.mpas'
TARGET = get_target('STM32H743VI')
SEED = 20261213


def inline_copy():
    data = UNIT.read_bytes()
    for op in (b'+', b'*'):
        header = b'operator ' + op + b' (const Left, Right: TComplex) Value: TComplex;'
        assert data.count(header) == 2, 'Expected one declaration and one implementation'
        data = data.replace(header, header + b' inline;')
    path = WORK / 'ArmMath.mpas'
    path.write_bytes(data)
    return path


def cases():
    yield (0, 0, 4, -2, 1, -3)
    yield (1, 0, -5, 6, 5, -6)
    yield (0, 1, 0, 1, 0, 0)
    yield (1.5, -2, -0.5, 4, -3.25, 0.125)
    # Products and sums are exact in binary32. Compare against Python complex.
    rng = random.Random(SEED)
    for _ in range(64):
        yield tuple(rng.randint(-512, 512) / 16 for _ in range(6))


def measure(out, routine):
    names = (out / 'ComplexProbe.symbols.txt').read_text(encoding='ascii')
    symbols = {p[2]: int(p[0], 16) for line in names.splitlines() if len(p := line.split()) == 3}
    prefix = 'P$COMPLEXPROBE_$$_'
    entry = symbols[prefix + routine.upper()]
    a, b, c, z = [symbols['U_$' + prefix + name] for name in 'ABCZ']
    assembly = (out / 'ComplexProbe.disasm.txt').read_text(encoding='ascii')
    mnemonics = {int(pc, 16): mnemonic for pc, mnemonic in re.findall(
        r'^\s*([0-9a-f]+):\s+[0-9a-f]{4}\s+(?:[0-9a-f]{4}\s+)?([a-z][\w.]*)', assembly, re.M)}

    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(TARGET.flash_base, TARGET.flash_bytes, UC_PROT_READ | UC_PROT_EXEC)
    cpu.mem_map(TARGET.ram_base, TARGET.ram_bytes)
    cpu.mem_write(TARGET.flash_base, (out / 'ComplexProbe.bin').read_bytes())
    # Enter the linked routine directly, with the FPU enabled and a sentinel return PC.
    cpu.reg_write(UC_ARM_REG_C1_C0_2, 0x00F00000)
    cpu.reg_write(UC_ARM_REG_FPEXC, 1 << 30)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    cpu.reg_write(UC_ARM_REG_SP, TARGET.stack_top)
    cpu.reg_write(UC_ARM_REG_LR, TARGET.flash_base | 1)
    initial = cpu.context_save()
    trace = []

    def step(machine, pc, width, _):
        trace.append((pc, width, machine.reg_read(UC_ARM_REG_SP)))

    cpu.hook_add(UC_HOOK_CODE, step)
    reference_trace = None
    for case in cases():
        cpu.context_restore(initial)
        trace.clear()
        inputs = [(address, struct.pack('<ff', *case[i:i+2]))
                  for i, address in zip((0, 2, 4), (a, b, c))]
        for address, raw in inputs:
            cpu.mem_write(address, raw)
        cpu.mem_write(z, b'\xff' * 8)
        cpu.mem_write(TARGET.stack_top - 256, b'\xa5' * 256)
        cpu.emu_start(entry | 1, TARGET.flash_base, count=256)
        assert cpu.reg_read(UC_ARM_REG_PC) == TARGET.flash_base
        assert cpu.reg_read(UC_ARM_REG_SP) == TARGET.stack_top
        assert all(cpu.mem_read(address, 8) == raw for address, raw in inputs)
        expected = complex(*case[:2]) * complex(*case[2:4]) + complex(*case[4:])
        actual = complex(*struct.unpack('<ff', cpu.mem_read(z, 8)))
        assert actual == expected, (out, routine, case, actual, expected)
        if reference_trace is None:
            reference_trace = trace.copy()
        assert trace == reference_trace, (routine, case)

    ops = [mnemonics[pc] for pc, _, _ in trace]
    counts = {op: ops.count(op) for op in ('vmul.f32', 'vadd.f32', 'vsub.f32')}
    assert counts == {'vmul.f32': 4, 'vadd.f32': 3, 'vsub.f32': 1}, counts
    return {'instructions': len(trace), 'executedInstructionBytes': sum(width for _, width, _ in trace),
            'peakStackBytes': TARGET.stack_top - min(sp for _, _, sp in trace),
            'calls': ops.count('bl') + ops.count('blx'), 'arithmetic': counts}


def run(profile, variant, unit):
    out = WORK / variant / profile
    built = apc.build(PROBE, [unit], out, profile, target=TARGET.name)
    assert built['fpu'] == 'VFPV3_D16'
    assert sha(out / 'ComplexProbe.bin') == built['sha256']
    operators = measure(out, 'WithOperators')
    fields = measure(out, 'WithFields')
    assert fields['calls'] == 0
    print(profile, variant, operators, fields, flush=True)
    return {'flags': built['optimizationFlags'], 'rtlFingerprint': built['rtlFingerprint'],
            'flashBytes': built['flashBytes'], 'staticRamBytes': built['staticRamBytes'],
            'binSha256': built['sha256'], 'unitSha256': sha(unit),
            'operators': operators, 'fields': fields}


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    WORK.mkdir(parents=True, exist_ok=True)
    report = {'target': TARGET.name, 'fpu': 'VFPV3_D16', 'hardwareTested': False,
              'emulator': engine_info(), 'cpuModel': 'Cortex-M7',
              'scope': 'Per invocation, entry to return including callees. No startup or caller BL. No cycles.',
              'caseCountPerRoutine': len(list(cases())), 'seed': SEED,
              'caseSha256': hashlib.sha256(b''.join(struct.pack('<6f', *x) for x in cases())).hexdigest(),
              'compilerSha256': sha(ROOT / 'fpc-arm/source/compiler/ppcrossarm.exe'),
              'scriptSha256': sha(Path(__file__)), 'probeSha256': sha(PROBE), 'profiles': {}}
    modified = inline_copy()
    for profile in ('debug', 'release'):
        stock = run(profile, 'stock', UNIT)
        inline = run(profile, 'inline', modified)
        assert stock['fields'] == inline['fields']
        assert stock['operators']['calls'] == 2
        assert inline['operators']['calls'] == 0
        assert inline['operators']['instructions'] < stock['operators']['instructions']
        report['profiles'][profile] = {'stock': stock, 'inline': inline}
    report['status'] = 'passed'
    path = ROOT / 'reports/operator-codegen.json'
    path.write_bytes((json.dumps(report, indent=2) + '\n').encode())
    print(f"Passed {report['caseCountPerRoutine']} inputs per routine and image.")


if __name__ == '__main__':
    main()
