"""Verify the selected FPU, cross-call arithmetic, and explicit software mode."""
import re
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import apc
import arm_emulator as emulator
from compat.targets import TARGETS
import run_dma_config as config
from unicorn import UC_MODE_MCLASS, Uc
from unicorn.arm_const import UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC, UC_CPU_ARM_CORTEX_A7


WORK = apc.ROOT/'build/fpu-modes'
MARKER = 0x600D00F1
EXPECTED = [27, 6, 16777217]
EXPECTED_DEFAULTS = {
    'STM32G030F6': 'SOFT',
    'STM32F103RB': 'SOFT',
    'STM32F401CC': 'FPV4_S16',
    'STM32F401RC': 'FPV4_S16',
    'STM32F401RE': 'FPV4_S16',
    'STM32F405RG': 'FPV4_S16',
    'STM32F407VG': 'FPV4_S16',
    'STM32F767ZI': 'VFPV3_D16',
    'STM32H743VI': 'VFPV3_D16',
    'STM32H723ZG': 'VFPV3_D16',
}
PROGRAM = '''program FpuModes;
var Left32, Right32, Product32: Real;
    Left64, Right64, Product64, Large64: Extended;
    Results: array[0..3] of DWord;
begin
  Left32:=1.5; Right32:=2.25; Product32:=Left32*Right32;
  Left64:=6.0; Right64:=0.125; Product64:=Left64*Right64;
  Results[0]:=Round(Product32*8.0);
  Results[1]:=Round(Product64*8.0);
  Large64:=16777216.0;
  Results[2]:=Round(Large64+1.0);
  if (SizeOf(Product32)=4) and (SizeOf(Product64)=8) then Results[3]:=$600D00F1;
  while true do;
end.
'''


def vfpv3_model(arch, mode):
    """Unicorn Cortex-M7 rejects VMOV.F64 immediate; use its VFPv3 A7 core for arithmetic."""
    cpu = Uc(arch, mode & ~UC_MODE_MCLASS)
    set_model = cpu.ctl_set_cpu_model

    def select(_):
        set_model(UC_CPU_ARM_CORTEX_A7)
        cpu.reg_write(UC_ARM_REG_C1_C0_2, 0x00F00000)
        cpu.reg_write(UC_ARM_REG_FPEXC, 1 << 30)

    cpu.ctl_set_cpu_model = select
    return cpu


def build_and_check(source, out, profile, target, request='auto', expected_mode=None):
    expected_mode = expected_mode or EXPECTED_DEFAULTS[target.name]
    result = apc.build(source, [], out, profile, target=target.name, fpu=request)
    assert result['fpu'] == expected_mode
    asm = (out/'FpuModes.disasm.txt').read_text()
    attrs = (out/'FpuModes.attributes.txt')
    mul32 = re.search(r'\bvmul\.f32\b', asm) is not None
    mul64 = re.search(r'\bvmul\.f64\b', asm) is not None
    soft32 = re.search(r'\bblx?\s+\w+\s+<float32_mul>', asm) is not None
    soft64 = re.search(r'\bblx?\s+\w+\s+<float64_mul>', asm) is not None
    assert (mul32, mul64, soft32, soft64) == {
        'SOFT': (False, False, True, True),
        'FPV4_S16': (True, False, False, True),
        'VFPV3_D16': (True, True, False, False),
    }[expected_mode], (target.name, profile, expected_mode)
    observer = Uc
    if expected_mode != 'SOFT':
        startup = asm.split('<_START>:', 1)[1].split('<_haltproc>:', 1)[0]
        assert 'e000ed88' in startup and 'e000ef34' in startup
        assert re.search(r'\bdsb\b[^\n]*\n[^\n]*\bisb\b', startup)
        assert 'Tag_ABI_VFP_args' not in attrs.read_text()
    if expected_mode == 'VFPV3_D16':
        assert re.search(r'\bvcvt\.f64\.f32\b', asm)
        observer = vfpv3_model
    with patch.object(emulator, 'Uc', observer):
        values, _ = emulator.execute_target(out, 'FpuModes', len(EXPECTED), MARKER, target)
    assert values == EXPECTED, (target.name, profile, expected_mode, values)


def reject(source, target, *, request='auto'):
    try:
        apc.build(source, [], WORK/'rejected', 'release', target=target, fpu=request)
    except ValueError as exc:
        assert 'TARGET003' in str(exc), exc
    else:
        raise AssertionError(f'Accepted unavailable or conflicting FPU for {target}')


def main():
    source = config.write(WORK/'inputs'/'FpuModes.mpas', PROGRAM)
    assert set(TARGETS) == set(EXPECTED_DEFAULTS), 'Update the documented FPU target matrix'
    for target in TARGETS.values():
        for profile in ('debug', 'release'):
            build_and_check(source, WORK/target.name/profile, profile, target)
    f401 = TARGETS['STM32F401RC']
    directive = config.write(WORK/'inputs'/'SoftDirective.mpas', '{$FPUTYPE SOFT}\n'+PROGRAM)
    for name in ('STM32F401RC', 'STM32F767ZI', 'STM32H743VI'):
        target = TARGETS[name]
        cmd = WORK/name/'cli-soft'
        build_and_check(source, cmd, 'release', target, 'soft', 'SOFT')
        out = WORK/name/'directive-soft'
        build_and_check(directive, out, 'release', target, expected_mode='SOFT')
        assert (out/'FpuModes.bin').read_bytes() == (cmd/'FpuModes.bin').read_bytes()
    inactive = config.write(WORK/'inputs'/'InactiveDirective.mpas', '{$ifdef UNSET}{$FPUTYPE SOFT}{$endif}\n'+PROGRAM)
    build_and_check(inactive, WORK/f401.name/'inactive', 'release', f401)
    bad = config.write(WORK/'inputs'/'UnavailableDirective.mpas', '{$FPUTYPE VFPV3_D16}\n'+PROGRAM)
    reject(source, 'STM32G030F6', request='hardware')
    reject(source, 'STM32F103RB', request='hardware')
    reject(bad, 'STM32F103RB')
    reject(directive, f401.name, request='hardware')
    reject(bad, f401.name)
    print('FPU defaults and overrides passed; Single, Extended and cross-call preservation verified.')


if __name__ == '__main__':
    main()
