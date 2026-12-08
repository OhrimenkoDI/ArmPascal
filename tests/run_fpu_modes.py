"""Verify the selected FPU, cross-call arithmetic, and explicit software mode."""
import re
from unittest.mock import patch

import apc
import arm_emulator as emulator
from compat.targets import TARGETS
import run_dma_config as config
from unicorn import UC_MODE_MCLASS, Uc
from unicorn.arm_const import UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC, UC_CPU_ARM_CORTEX_A7


WORK = apc.ROOT/'build/fpu-modes'
MARKER = 0x600D00F1
EXPECTED = [27, 6, 16777217]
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
  Results[3]:=$600D00F1;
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
    expected_mode = expected_mode or target.hardware_fpu
    result = apc.build(source, [], out, profile, target=target.name, fpu=request)
    assert result['fpu'] == expected_mode
    asm = (out/'FpuModes.disasm.txt').read_text()
    attrs = (out/'FpuModes.attributes.txt')
    if expected_mode == 'SOFT':
        assert not re.search(r'\bvmul\.f(?:32|64)\b', asm)
        observer = Uc
    else:
        assert 'e000ed88' in asm and 'e000ef34' in asm
        assert re.search(r'\bvmul\.f32\b', asm)
        assert ('Tag_ABI_VFP_args' not in attrs.read_text())
        if expected_mode == 'FPV4_S16':
            assert '<float64_mul>:' in asm and not re.search(r'\bvmul\.f64\b', asm)
            observer = Uc
        else:
            assert re.search(r'\bvmul\.f64\b', asm) and re.search(r'\bvcvt\.f64\.f32\b', asm)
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
    for target in TARGETS.values():
        for profile in ('debug', 'release'):
            build_and_check(source, WORK/target.name/profile, profile, target)
    f401 = TARGETS['STM32F401RC']
    directive = config.write(WORK/'inputs'/'SoftDirective.mpas', '{$FPUTYPE SOFT}\n'+PROGRAM)
    cmd = WORK/f401.name/'cli-soft'
    build_and_check(source, cmd, 'release', f401, 'soft', 'SOFT')
    out = WORK/f401.name/'directive-soft'
    build_and_check(directive, out, 'release', f401, expected_mode='SOFT')
    assert (out/'FpuModes.bin').read_bytes() == (cmd/'FpuModes.bin').read_bytes()
    inactive = config.write(WORK/'inputs'/'InactiveDirective.mpas', '{$ifdef UNSET}{$FPUTYPE SOFT}{$endif}\n'+PROGRAM)
    build_and_check(inactive, WORK/f401.name/'inactive', 'release', f401)
    bad = config.write(WORK/'inputs'/'UnavailableDirective.mpas', '{$FPUTYPE VFPV3_D16}\n'+PROGRAM)
    reject(source, 'STM32G030F6', request='hardware')
    reject(directive, f401.name, request='hardware')
    reject(bad, f401.name)
    print('FPU defaults and overrides passed; Single, Extended and cross-call preservation verified.')


if __name__ == '__main__':
    main()
