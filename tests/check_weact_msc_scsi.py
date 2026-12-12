"""Build the freestanding SCSI planner and compare machine results to host vectors."""
import hashlib
import json
from pathlib import Path
import random
import re
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tmp/testdeps')]
from apc import backend
from compat.rtl import ensure_compact_rtl
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS
from unicorn.arm_const import (UC_CPU_ARM_CORTEX_M7, UC_ARM_REG_XPSR, UC_ARM_REG_PC,
                               UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2)

WORK = ROOT/'build/weact-scsi'
UNIT = ROOT/'libraries/stm32cube/h7/weact_msc_scsi.pas'
PROBE = ROOT/'tests/fixtures/mini_h743_pascal/scsi_probe.pas'
FPC = ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'
BASE, LIMIT, OUTPUT = 0x24000000, 0x24080000, 0x24010000
FLAGS = ['-mcpu=cortex-m7', '-mthumb', '-mfpu=fpv5-d16', '-mfloat-abi=softfp']


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def vectors():
    inputs, expected = bytearray(), bytearray()
    pending = [0, 0]

    def case(op, action, error=0, lun=0, cap=1024, ro=False, event=0,
             lba=0, n=0, alloc=0, size=None, flags=0, change=None, length=0):
        cdb = bytearray(16)
        cdb[0:2] = bytes([op, flags])
        if op in (3, 0x12):
            struct.pack_into('>H', cdb, 3, alloc)
        elif op in (0x28, 0x2a):
            struct.pack_into('>I', cdb, 2, lba)
            struct.pack_into('>H', cdb, 7, n)
        if change:
            cdb[change[0]] = change[1]
        if size is None:
            size = 6 if op in (0, 3, 0x12) else 10
        inputs.extend(struct.pack('<IBBBB16s', cap, lun, size, ro, event, cdb))
        if event == 1:
            pending[:] = [0, 0]
        if lun <= 1:
            if event in (2, 3):
                pending[lun] = 0x311 if event == 2 else 0x303
            if error:
                pending[lun] = error
        sense = pending[lun] if lun <= 1 else 0x525
        data = bytearray.fromhex('700000000000000a00000000000000000000')
        data[2], data[12] = divmod(sense, 256)
        if action in (5, 6):
            length = n*4096
        else:
            lba = n = 0
        expected.extend(struct.pack('<IIIB18sB', lba, n, length, action, data, 0xa5))
        if event == 4 and action == 3 and length:
            pending[lun] = 0

    case(0, 1)
    case(0, 0, 0x23a, lun=1, cap=0)
    case(0x2a, 0, 0x727, ro=True, n=1)
    case(3, 3, lun=1, alloc=18, length=18, event=4)
    case(3, 3, alloc=0, event=4)
    case(3, 3, alloc=7, length=7)
    case(3, 3, alloc=255, length=18, event=4)
    case(3, 3, alloc=18, length=18)
    case(3, 3, lun=1, alloc=18, length=18)
    case(0x12, 2, cap=0, alloc=256, length=36)
    case(0x12, 2, alloc=5, length=5)
    case(0x12, 0, 0x524, flags=1)
    case(0x25, 4, length=8, event=1)
    case(0x25, 0, 0x524, change=(8, 1))
    case(0x25, 0, 0x23a, cap=0)
    case(0x28, 5, lba=1023, n=1, event=1)
    case(0x28, 0, 0x521, lba=0xffffffff, n=1)
    case(0x2a, 0, 0x521, lba=0xfffffffe, n=3)
    case(0x28, 1, n=0)
    case(0x2a, 1, n=0, ro=True)
    case(0x2a, 6, lun=1, cap=4096, lba=0x102, n=0x103, flags=0x18)
    case(0x28, 0, 0x524, size=6)
    case(0x28, 0, 0x524, change=(6, 1))
    case(0x28, 0, 0x524, flags=0x20)
    case(0x2a, 0, 0x524, change=(9, 1))
    case(0xff, 0, 0x520)
    case(0x03, 0, lun=255, alloc=18)
    case(3, 3, event=2, alloc=18, length=18)
    case(3, 3, lun=1, event=3, alloc=18, length=18)
    case(3, 3, event=4, alloc=18, length=18)
    case(3, 3, lun=1, event=4, alloc=18, length=18)
    case(3, 3, event=1, alloc=18, length=18)
    count = len(inputs)//24
    rng = random.Random(743)
    for _ in range(1200):
        cap = rng.choice([0, 256, 1024, 2048, 4096, 0xffffffff])
        lba = rng.choice([0, 1, max(cap-1, 0), cap, 0xfffffffe, rng.getrandbits(32)])
        n = rng.choice([0, 1, 2, 256, 65535, rng.getrandbits(16)])
        op = rng.choice([0x28, 0x2a])
        ro = bool(rng.getrandbits(1))
        if not cap:
            action, error = 0, 0x23a
        elif not n:
            action, error = 1, 0
        elif lba+n > cap:
            action, error = 0, 0x521
        elif ro and op == 0x2a:
            action, error = 0, 0x727
        else:
            action, error = (5 if op == 0x28 else 6), 0
        case(op, action, error, rng.randrange(2), cap, ro, lba=lba, n=n)
    return bytes(inputs), bytes(expected), count


def emulate(binary, symbols, inputs, expected, count):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(BASE, LIMIT-BASE)
    cpu.mem_write(BASE, binary)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    cpu.reg_write(UC_ARM_REG_SP, LIMIT)
    for entry, size in [(BASE, count), (symbols['RunScsi'], len(inputs)//24)]:
        stop = symbols['ProbeDone']
        cpu.mem_write(OUTPUT-4, b'\xcc'*(size*32+8))
        if entry != BASE:
            cpu.mem_write(BASE+0x30000, inputs)
            for reg, value in [(UC_ARM_REG_R0, BASE+0x30000), (UC_ARM_REG_R1, OUTPUT),
                               (UC_ARM_REG_R2, size), (UC_ARM_REG_LR, stop | 1)]:
                cpu.reg_write(reg, value)
        cpu.emu_start(entry | 1, stop, count=2000000)
        assert cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == LIMIT
        actual = bytes(cpu.mem_read(OUTPUT-4, size*32+8))
        assert actual[:4] == actual[-4:] == b'\xcc'*4
        for i in range(size):
            a, b = actual[4+i*32:36+i*32], expected[i*32:32+i*32]
            assert a == b, (i, a.hex(), b.hex())


def build(out, gnu, rtl, opt):
    inputs, expected, count = vectors()
    (out/'vectors.bin').write_bytes(inputs[:24*count])
    (out/'expected.bin').write_bytes(expected[:32*count])
    (out/'entry.s').write_text(f""".syntax unified
.thumb
.section .text.entry, "ax"
.global ProbeEntry
.thumb_func
ProbeEntry:
    cpsid i
    ldr sp, ={LIMIT}
    ldr r0, =Vectors
    ldr r1, ={OUTPUT}
    movs r2, #{count}
    bl RunScsi
.global ProbeDone
.thumb_func
ProbeDone:
    bkpt #0
    b ProbeDone
.ltorg
.balign 4
Vectors:
    .incbin "vectors.bin"
""", encoding='ascii')
    (out/'ram.ld').write_text("""ENTRY(ProbeEntry)
MEMORY { SRAM (rwx) : ORIGIN = 0x24000000, LENGTH = 64K }
SECTIONS {
 .text : { KEEP(*(.text.entry)) *(.text .text.* .rodata .rodata.*) . = ALIGN(4); } > SRAM
 .data : { *(.data .data.*) } > SRAM
 .bss : { *(.bss .bss.* COMMON) } > SRAM
 ASSERT(SIZEOF(.bss) == 0 && SIZEOF(.data) == 0, "No globals in this test")
}
""", encoding='ascii')

    def run(*cmd):
        return subprocess.check_output(list(map(str, cmd)), cwd=out, text=True)

    run(FPC, '-n', '-B', '-Tembedded', '-CpARMV7EM', '-CfVFPV3_D16', '-CaEABI', opt,
        '-CX', '-FD'+str(gnu), '-XParm-none-eabi-', '-Fu'+str(rtl), '-Fu'+str(UNIT.parent),
        '-FU'+str(out), PROBE)
    tool = lambda name: gnu/('arm-none-eabi-'+name+'.exe')
    run(tool('gcc'), *FLAGS, '-nostdlib', '-T', 'ram.ld', '-Wl,--gc-sections', 'entry.s',
        'scsi_probe.o', 'weact_msc_scsi.o', '-o', 'probe.elf')
    run(tool('objcopy'), '-O', 'binary', 'probe.elf', 'probe.bin')
    listing = run(tool('objdump'), '-d', 'probe.elf')
    (out/'probe.disasm.txt').write_bytes(listing.encode('ascii'))
    symbols = {k: int(v, 16) for v, k in re.findall(r'^([0-9a-f]{8}) [Tt] (\S+)$',
               run(tool('nm'), '-n', 'probe.elf'), re.M)}
    assert symbols['ProbeEntry'] == BASE
    binary = (out/'probe.bin').read_bytes()
    assert len(binary) <= OUTPUT-BASE and len(binary)%4 == 0
    emulate(binary, symbols, inputs, expected, count)
    return dict(binSha256=sha(out/'probe.bin'), bytes=len(binary), fixedCases=count,
                extraCases=len(inputs)//24-count, expectedSha256=sha(out/'expected.bin'),
                output=hex(OUTPUT), outputBytes=count*32, stop=hex(symbols['ProbeDone']))


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    module = backend()
    rtl = ensure_compact_rtl(module, 'ARMV7EM', 'VFPV3_D16', eabi=True)
    gnu = Path(module.tools({'root': ROOT})['armGnuBin'])
    WORK.mkdir(exist_ok=True, parents=True)
    with module.project_lock(WORK):
        report = dict(inputs={p.relative_to(ROOT).as_posix(): sha(p)
                              for p in (UNIT, PROBE, Path(__file__), FPC)}, emulation={})
        for name, opt in [('debug', '-O-'), ('release', '-O2')]:
            out = WORK/name
            out.mkdir(exist_ok=True)
            report['emulation'][name] = build(out, gnu, rtl, opt)
            print(name, report['emulation'][name])
        (WORK/'verified.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
