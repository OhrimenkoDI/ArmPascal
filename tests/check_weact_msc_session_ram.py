"""Link a standalone STM32H743 session test. No physical peripheral access."""
from pathlib import Path
import json
import re
import shutil
import struct
import subprocess
from check_weact_msc_scsi import (ROOT, FPC, FLAGS, backend, ensure_compact_rtl, sha,
    Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_CPU_ARM_CORTEX_M7,
    UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_XPSR)

WORK = ROOT/'build/weact-session/ram'
HAL = ROOT/'libraries/stm32cube/h7'
PROBE = ROOT/'tests/fixtures/mini_h743_pascal/session_ram.pas'
BASE, LIMIT, OUTPUT = 0x24010000, 0x24080000, 0x24060000
# Build the two driver substitutes in an isolated directory. No real HAL I/O.
SPI = """unit w25qxx_spi1;
{$mode objfpc}
interface
var
  EraseCount, ProgramCount, Unexpected: LongWord;
  FailRead, FailErase: Boolean;
function W25Q_SPI_Init: LongWord;
function W25Q_SPI_Capacity: LongWord;
function W25Q_SPI_Read(P: PByte; A, N: LongWord): LongWord;
function W25Q_SPI_EraseSector(A: LongWord): LongWord;
function W25Q_SPI_WriteNoCheck(P: PByte; A, N: LongWord): LongWord;
implementation
var Media: array[0..8191] of Byte;
function W25Q_SPI_Init: LongWord;
begin
  EraseCount := 0; ProgramCount := 0; Unexpected := 0;
  FailRead := False; FailErase := False; Result := 0;
end;
function W25Q_SPI_Capacity: LongWord;
begin Result := $400000; end;
function W25Q_SPI_Read(P: PByte; A, N: LongWord): LongWord;
var I: LongWord;
begin
  if FailRead then Exit(3);
  if (A >= 8192) or (N = 0) or (N > 8192-A) then Exit(1);
  for I := 0 to N-1 do P[I] := Media[A+I];
  Result := 0;
end;
function W25Q_SPI_EraseSector(A: LongWord): LongWord;
var I: LongWord;
begin
  if FailErase then Exit(3);
  if (A <> 0) and (A <> 4096) then Exit(1);
  Inc(EraseCount);
  for I := 0 to 4095 do Media[A+I] := 255;
  Result := 0;
end;
function W25Q_SPI_WriteNoCheck(P: PByte; A, N: LongWord): LongWord;
var I: LongWord;
begin
  if ((A <> 0) and (A <> 4096)) or (N <> 4096) then Exit(1);
  Inc(ProgramCount);
  for I := 0 to N-1 do Media[A+I] := Media[A+I] and P[I];
  Result := 0;
end;
end.
"""
QUAD = """unit w25qxx_qspi;
{$mode objfpc}
interface
const w25qxx_Capacity = $1000000;
function w25qxx_Init(Enable: Boolean): LongWord;
function W25qxx_Read(P: PByte; A, N: LongWord): LongWord;
function W25qxx_EraseSector(A: LongWord): LongWord;
function W25qxx_WriteNoCheck(P: PByte; A, N: LongWord): LongWord;
implementation
uses w25qxx_spi1;
function w25qxx_Init(Enable: Boolean): LongWord;
begin Result := 0; end;
function W25qxx_Read(P: PByte; A, N: LongWord): LongWord;
begin Inc(Unexpected); Result := 1; end;
function W25qxx_EraseSector(A: LongWord): LongWord;
begin Inc(Unexpected); Result := 1; end;
function W25qxx_WriteNoCheck(P: PByte; A, N: LongWord): LongWord;
begin Inc(Unexpected); Result := 1; end;
end.
"""


def build(out, rtl, gnu, opt):
    files = [HAL/(name+'.pas') for name in ('weact_msc_scsi', 'weact_msc_session',
             'weact_msc_storage', 'stm32h7xx_hal_def')] + [PROBE]
    out.mkdir(exist_ok=True, parents=True)
    shutil.copyfile(HAL/'weact_msc_session.inc', out/'weact_msc_session.inc')
    for path in files:
        shutil.copyfile(path, out/path.name)
    for name, source in [('w25qxx_spi1', SPI), ('w25qxx_qspi', QUAD)]:
        (out/(name+'.pas')).write_bytes(source.replace('\n','\r\n').encode('ascii'))
    (out/'entry.s').write_text(f""".syntax unified
.thumb
.section .text.entry, "ax"
.global ProbeEntry
.thumb_func
ProbeEntry:
    cpsid i
    ldr sp, ={LIMIT}
    ldr r0, =__begin
    ldr r1, =__end
    movs r2, #0
1:  cmp r0, r1
    bhs 2f
    str r2, [r0], #4
    b 1b
2:  ldr r0, ={OUTPUT}
    bl RunSession
.global ProbeDone
.thumb_func
ProbeDone:
    bkpt #0
    b ProbeDone
.ltorg
""", encoding='ascii')
    (out/'ram.ld').write_text(f"""ENTRY(ProbeEntry)
MEMORY {{ SRAM (rwx) : ORIGIN = {BASE}, LENGTH = {OUTPUT-BASE} }}
SECTIONS {{
 .text : {{ KEEP(*(.text.entry)) *(.text .text.* .rodata .rodata.*) }} > SRAM
 .data : {{ *(.data .data.*) . = ALIGN(4); }} > SRAM
 .bss (NOLOAD) : ALIGN(4) {{ __begin = .; *(.bss .bss.* COMMON) . = ALIGN(4); __end = .; }} > SRAM
}}
""", encoding='ascii')

    def run(*cmd):
        return subprocess.check_output(list(map(str, cmd)), cwd=out, text=True)

    def tool(name):
        return gnu/('arm-none-eabi-'+name+'.exe')

    run(FPC, '-n', '-B', '-Tembedded', '-CpARMV7EM', '-CfVFPV3_D16', '-CaEABI', opt,
        '-CX', '-FD'+str(gnu), '-XParm-none-eabi-', '-Fu'+str(rtl), '-FU'+str(out), PROBE.name)
    objects = [p.stem+'.o' for p in files if p.stem != 'stm32h7xx_hal_def'] + ['w25qxx_spi1.o', 'w25qxx_qspi.o', rtl/'system.o']
    run(tool('gcc'), *FLAGS, '-nostdlib', '-T', 'ram.ld', '-Wl,--gc-sections', 'entry.s',
        *objects, '-o', 'probe.elf')
    run(tool('objcopy'), '-O', 'binary', 'probe.elf', 'probe.bin')
    listing = run(tool('objdump'), '-d', 'probe.elf')
    (out/'probe.disasm.txt').write_bytes(listing.encode('ascii'))
    symbols = {k: int(v, 16) for v, k in re.findall(r'^([0-9a-f]{8}) [TtBb] (\S+)$',
               run(tool('nm'), '-n', 'probe.elf'), re.M)}
    assert symbols['ProbeEntry'] == BASE and BASE <= symbols['__begin'] < symbols['__end'] <= OUTPUT
    binary = (out/'probe.bin').read_bytes()
    assert len(binary) <= OUTPUT-BASE and len(binary)%4 == 0
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(BASE, LIMIT-BASE)
    cpu.mem_write(BASE, b'\xa5'*(LIMIT-BASE))
    cpu.mem_write(BASE, binary)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    stop = symbols['ProbeDone']
    cpu.emu_start(BASE | 1, stop, count=5000000)
    assert cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == LIMIT
    raw = bytes(cpu.mem_read(OUTPUT, 28))
    result = struct.unpack('<7I', raw)
    print(result, flush=True)
    assert result[0] == 0x53435349 and result[1] >= 60 and result[2:] == (0, 0, 2, 2, 0), result
    assert bytes(cpu.mem_read(OUTPUT-4, 4)+cpu.mem_read(OUTPUT+28, 4)) == b'\xa5'*8
    (out/'expected.bin').write_bytes(raw)
    return dict(binSha256=sha(out/'probe.bin'), bytes=len(binary), checks=result[1],
                expectedSha256=sha(out/'expected.bin'), entry=hex(BASE), stop=hex(stop),
                output=hex(OUTPUT), outputBytes=28, bssEnd=hex(symbols['__end']),
                sources={p.name: sha(out/p.name) for p in files+[HAL/'weact_msc_session.inc']})


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    module = backend()
    rtl = ensure_compact_rtl(module, 'ARMV7EM', 'VFPV3_D16', eabi=True)
    gnu = Path(module.tools({'root': ROOT})['armGnuBin'])
    WORK.mkdir(exist_ok=True, parents=True)
    with module.project_lock(WORK):
        report = dict(testSha256=sha(Path(__file__)), emulation={})
        for name, opt in [('debug','-O-'), ('release','-O2')]:
            report['emulation'][name] = build(WORK/name, rtl, gnu, opt)
            print(name, report['emulation'][name])
        (WORK/'verified.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
