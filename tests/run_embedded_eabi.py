"""Verify the explicit ARM embedded EABI at a C call boundary."""
from pathlib import Path
import re
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tmp/testdeps')]
from apc import backend
from compat.rtl import ensure_compact_rtl
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
from unicorn.arm_const import UC_CPU_ARM_CORTEX_M7, UC_ARM_REG_LR, UC_ARM_REG_SP
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3
from unicorn.arm_const import UC_ARM_REG_XPSR

SOURCE = """unit EmbeddedEabiProbe;
{$mode objfpc}

interface

procedure CallC(U8: Byte; S16: SmallInt; U16: Word); cdecl;
procedure CallConstants; cdecl;

implementation

procedure Observe(A, B, C, D: LongWord; E: Byte; F: SmallInt; G: Word);
  cdecl; external name 'Observe';

procedure CallC(U8: Byte; S16: SmallInt; U16: Word); cdecl; public name 'CallC';
begin
  Observe(1, 2, 3, 4, U8, S16, U16);
end;

procedure CallConstants; cdecl; public name 'CallConstants';
begin
  Observe(1, 2, 3, 4, 125, -257, $FEED);
end;

end.
"""

STUB = """  .syntax unified
  .thumb
  .global Observe
  .thumb_func
Observe:
  bx lr
"""


def main():
    module = backend()
    gnu = Path(module.tools({'root': ROOT})['armGnuBin'])
    compiler = ROOT / 'fpc-arm/source/compiler/ppcrossarm.exe'
    rtl = ensure_compact_rtl(module, 'ARMV7EM', 'VFPV3_D16', eabi=True)
    flash, ram = 0x08000000, 0x24000000
    for mode, optimize in [('debug', '-O-'), ('release', '-O2')]:
        dest = ROOT / 'build/embedded-eabi-regression' / mode
        dest.mkdir(parents=True, exist_ok=True)

        def run(exe, *args):
            return subprocess.check_output([str(exe), *map(str, args)], cwd=dest,
                                           timeout=60, text=True, stderr=subprocess.STDOUT)

        source = dest / 'EmbeddedEabiProbe.pas'
        source.write_bytes(SOURCE.replace('\n', '\r\n').encode('ascii'))
        (dest / 'Observe.s').write_text(STUB, encoding='ascii')
        run(compiler, '-n', '-Tembedded', '-CpARMV7EM', '-CfVFPV3_D16', '-CaEABI', optimize,
            '-FD' + str(gnu), '-XParm-none-eabi-', '-Fu' + str(rtl), '-FU' + str(dest), source)
        run(gnu / 'arm-none-eabi-as.exe', '-mcpu=cortex-m7', '-mthumb', '-o', 'Observe.o', 'Observe.s')
        run(gnu / 'arm-none-eabi-ld.exe', '-Ttext', hex(flash), '-e', 'CallC',
            '-o', 'probe.elf', 'EmbeddedEabiProbe.o', 'Observe.o')
        run(gnu / 'arm-none-eabi-objcopy.exe', '-O', 'binary', 'probe.elf', 'probe.bin')
        symbols = run(gnu / 'arm-none-eabi-nm.exe', 'probe.elf')
        addresses = {name: int(address, 16) for address, name in
                     re.findall(r'^([0-9a-f]+) T (CallC|CallConstants|Observe)$', symbols,
                                flags=re.M)}
        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
        cpu.mem_map(flash, 0x1000)
        cpu.mem_map(ram, 0x2000)
        cpu.mem_write(flash, (dest / 'probe.bin').read_bytes())
        cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
        regs = [UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3]
        observed = []

        def on_call(uc, _pc, _width, _user):
            sp = uc.reg_read(UC_ARM_REG_SP)
            observed.append((sp % 8, tuple(uc.reg_read(reg) for reg in regs),
                             struct.unpack('<3I', uc.mem_read(sp, 12))))
            uc.emu_stop()

        observe = addresses['Observe'] & ~1
        cpu.hook_add(UC_HOOK_CODE, on_call, begin=observe, end=observe)
        cases = [('CallC', 0x85, -30001, 0xABCD), ('CallC', 0, 789, 0xFFFF),
                 ('CallConstants', 125, -257, 0xFEED)]
        for entry, u8, s16, u16 in cases:
            cpu.mem_write(ram, b'\xA5' * 0x2000)
            cpu.reg_write(UC_ARM_REG_SP, ram + 0x1ff8)
            cpu.reg_write(UC_ARM_REG_LR, flash | 1)
            for reg, value in zip(regs, [u8, s16, u16]):
                cpu.reg_write(reg, value & 0xffffffff)
            cpu.emu_start(addresses[entry] | 1, 0, count=1000)
            expected = (0, (1, 2, 3, 4), (u8, s16 & 0xffffffff, u16))
            actual = observed.pop() if observed else None
            if actual != expected:
                raise RuntimeError(f'{mode}/{entry}: expected {expected}, got {actual}')
        print(f'{mode}: Cortex-M7 EABI call aligned, all stack argument words matched')


if __name__ == '__main__':
    main()
