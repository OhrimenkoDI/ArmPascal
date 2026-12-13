"""Build and model a standalone STM32H743 SDMMC1 test. No physical I/O."""
import argparse
import json
from pathlib import Path
import re
import struct
import subprocess
from check_weact_msc_scsi import (ROOT, FPC, FLAGS, backend, ensure_compact_rtl, sha,
    Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_CPU_ARM_CORTEX_M7,
    UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_ARM_REG_LR)
from unicorn import UC_HOOK_MEM_WRITE, UC_HOOK_CODE

WORK = ROOT/'build/weact-sd'
HAL = ROOT/'libraries/stm32cube/h7'
PROBE = ROOT/'tests/fixtures/mini_h743_pascal/sd_ram.pas'
BASE, LIMIT, OUTPUT = 0x24010000, 0x24080000, 0x24060000
RCC, SD = 0x58024400, 0x52007000


def model(binary, symbols, identity, fault):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for address, size in [(BASE, LIMIT-BASE), (0x58020000, 0x5000), (SD, 4096), (0xe000e000, 4096)]:
        cpu.mem_map(address, size)
    cpu.mem_write(BASE, binary)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    def put(a, v):
        cpu.mem_write(a, struct.pack('<I', v))
    def word(a):
        return int.from_bytes(cpu.mem_read(a, 4), 'little')
    put(RCC, 5)
    put(0x58020800, 0x55aa)
    put(0xe000ed14, 0x10000 if fault == 'cache' else 0)
    cid, sectors = identity or ((0x101, 0x202, 0x303, 0x404), 0x1000000)
    size = sectors//1024-1
    original = bytes((i*37+7) % 256 for i in range(512))
    data = original
    sequence = []
    writes = 0

    def write(machine, access, addr, width, value, _):
        nonlocal data, writes
        assert width == 4
        if addr == RCC and value & 0x1000000:
            # Updated on the first read below, after the simulated STR completes.
            return
        if addr == SD+0x38:
            assert value == 0x1fe00fff
            put(SD+0x34, 0)
        if addr != SD+12:
            return
        op = value & 63
        arg = word(SD+8)
        sequence.append(op)
        assert value & 0x1000 and op in (0, 8, 55, 41, 2, 3, 9, 7, 13, 6, 17, 24)
        put(SD+0x10, op)
        put(SD+0x14, {8: 0x1aa, 41: 0xc0ff8000, 3: 0x12340000, 13: 0x900}.get(op, 0))
        status = {0: 128, 41: 1}.get(op, 64)
        if op == 8 and fault == 'timeout':
            status = 4
        if op == 2:
            for i, val in enumerate(cid):
                put(SD+0x14+i*4, val ^ (1 if fault == 'identity' else 0))
        if op == 9:
            for i, val in enumerate((0x40000000, size >> 16, (size & 65535) << 16, 0)):
                put(SD+0x14+i*4, val)
        if op in (17, 24):
            assert arg == sectors-1 and value & 0x40
            assert word(SD+0x50) == 1 and word(SD+0x28) == 512
            assert word(SD+4) == 0x4002 and word(SD+0x2c) == (0x92 if op == 17 else 0x90)
            ptr = word(SD+0x58)
            assert ptr in [OUTPUT+128, OUTPUT+640, OUTPUT+1152]
            if op == 17:
                cpu.mem_write(ptr, data)
                if fault == 'crc':
                    status |= 2
                if fault == 'verify' and writes == 1:
                    cpu.mem_write(ptr, bytes([data[0] ^ 1]))
            else:
                assert identity and fault != 'identity'
                writes += 1
                data = bytes(cpu.mem_read(ptr, 512))
                pattern = bytes(b ^ (((i*73+17) | 1) & 255) for i, b in enumerate(original))
                assert data == (pattern if writes == 1 else original)
            status |= 256
        put(SD+0x34, status)

    def pll(machine, access, addr, width, value, _):
        if word(RCC) & 0x1000000:
            put(RCC, word(RCC) | 0x2000000)

    from unicorn import UC_HOOK_MEM_READ
    cpu.hook_add(UC_HOOK_MEM_WRITE, write, begin=SD, end=SD+0x60)
    cpu.hook_add(UC_HOOK_MEM_READ, pll, begin=RCC, end=RCC+3)
    delay, = [v for k, v in symbols.items() if '_$$_DELAY$' in k]
    cpu.hook_add(UC_HOOK_CODE, lambda m, a, n, u: m.reg_write(UC_ARM_REG_PC, m.reg_read(UC_ARM_REG_LR)),
                 begin=delay, end=delay)
    stop = symbols['ProbeDone']
    cpu.emu_start(BASE | 1, stop, count=3000000)
    assert cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == LIMIT
    assert (word(0x58020800) & 65535) == 0x55aa
    assert word(SD+0x50) == 0 and data == original
    if fault:
        assert word(OUTPUT) == 0 and word(OUTPUT+4) == dict(timeout=2, cache=3, crc=3, identity=5, verify=8)[fault]
        assert writes == (2 if fault == 'verify' else 0)
    else:
        assert word(OUTPUT) == 0x53443034 and word(OUTPUT+12) == sectors-1
        assert writes == (2 if identity else 0)
        assert sequence.count(17) == (4 if identity else 2)
    if 'WEACT_SD_SESSION' in ' '.join(symbols) and fault != 'timeout':
        assert cpu.mem_read(OUTPUT+88, 8) == struct.pack('>II', sectors-1, 512)
        assert word(OUTPUT+96) == 65535*512
    return sequence


def build(gnu, rtl, opt, identity, work, probe, session):
    out = work/('write' if identity else 'read')/('release' if opt == '-O2' else 'debug')
    out.mkdir(exist_ok=True, parents=True)
    extra = []
    if identity:
        cid, sectors = identity
        assert len(cid) == 4 and 1024 <= sectors <= 0xfffffc00 and sectors%1024 == 0
        lines = [f'if Card.CID[{i}] <> \x24{val:08X} then Exit;' for i, val in enumerate(cid)]
        lines.append(f'if Card.Sectors <> {sectors} then Exit;')
        (out/'identity.inc').write_bytes(('\r\n'.join(lines)+'\r\n').encode())
        extra = ['-dWRITE_TEST','-Fi'+str(out)]
    (out/'entry.s').write_text(f""".syntax unified
.thumb
.section .text.entry, "ax"
.global ProbeEntry
.thumb_func
ProbeEntry:
    cpsid i
    ldr sp, ={LIMIT}
    ldr r0, ={OUTPUT}
    bl ProbeSD
.global ProbeDone
.thumb_func
ProbeDone:
    bkpt #0
    b ProbeDone
.ltorg
""", encoding='ascii')
    # The SD session explicitly initializes its binding before use.
    check = '' if session else 'ASSERT(SIZEOF(.bss) == 0 && SIZEOF(.data) == 0, "No globals")'
    (out/'ram.ld').write_text(f"""ENTRY(ProbeEntry)
MEMORY {{ SRAM (rwx) : ORIGIN = {BASE}, LENGTH = {OUTPUT-BASE} }}
SECTIONS {{
 .text : {{ KEEP(*(.text.entry)) *(.text .text.* .rodata .rodata.*) . = ALIGN(4); }} > SRAM
 .data : {{ *(.data .data.*) . = ALIGN(4); }} > SRAM
 .bss : {{ *(.bss .bss.* COMMON) }} > SRAM
 {check}
}}
""", encoding='ascii')

    def run(*cmd):
        result = subprocess.run(list(map(str, cmd)), cwd=out, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(result.stdout+result.stderr)
        return result.stdout

    def tool(name):
        return gnu/('arm-none-eabi-'+name+'.exe')

    run(FPC, '-n', '-B', '-Tembedded', '-CpARMV7EM', '-CfVFPV3_D16', '-CaEABI', opt,
        '-CX', '-FD'+str(gnu), '-XParm-none-eabi-', '-Fu'+str(rtl), '-Fu'+str(HAL),
        '-FU'+str(out), *extra, probe)
    objects = [probe.stem+'.o', 'weact_sdmmc1.o']
    if session:
        objects += ['weact_msc_scsi.o', 'weact_sd_storage.o', 'weact_sd_session.o', rtl/'system.o']
    run(tool('gcc'), *FLAGS, '-nostdlib', '-T', 'ram.ld', '-Wl,--gc-sections', 'entry.s',
        *objects, '-o', 'probe.elf')
    run(tool('objcopy'), '-O', 'binary', 'probe.elf', 'probe.bin')
    listing = run(tool('objdump'), '-d', 'probe.elf')
    (out/'probe.disasm.txt').write_bytes(listing.encode('ascii'))
    symbols = {k: int(v, 16) for v, k in re.findall(r'^([0-9a-f]{8}) [Tt] (\S+)$',
               run(tool('nm'), '-n', 'probe.elf'), re.M)}
    assert symbols['ProbeEntry'] == BASE
    binary = (out/'probe.bin').read_bytes()
    assert len(binary) <= OUTPUT-BASE and len(binary)%4 == 0
    cases = ['', 'cache', 'crc', 'timeout'] + (['identity','verify'] if identity else [])
    checks = {f or 'normal': model(binary, symbols, identity, f) for f in cases}
    return dict(binSha256=sha(out/'probe.bin'), bytes=len(binary), cases=checks,
                entry=hex(BASE), stop=hex(symbols['ProbeDone']), output=hex(OUTPUT), outputBytes=1664)


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write-for', type=Path, help='Local verified read capture. Builds only.')
    parser.add_argument('--session', action='store_true', help='Route SD commands through SCSI')
    args = parser.parse_args()
    work = WORK.with_name('weact-sd-session') if args.session else WORK
    probe = PROBE.with_name('sd_session_ram.pas') if args.session else PROBE
    inputs = [Path(__file__), probe, HAL/'weact_sdmmc1.pas', FPC]
    if args.session:
        inputs += [HAL/name for name in ('weact_msc_scsi.pas', 'weact_msc_session.inc',
                   'weact_sd_storage.pas', 'weact_sd_session.pas', 'stm32h7xx_hal_def.pas')]
    identity = None
    if args.write_for:
        raw = args.write_for.read_bytes()
        assert len(raw) == 1664 and struct.unpack_from('<II',raw) == (0x53443034,0)
        assert raw[128:640] == raw[1152:] and any(raw[40:56])
        identity = struct.unpack_from('<4I',raw,40), struct.unpack_from('<I',raw,20)[0]
    module = backend()
    rtl = ensure_compact_rtl(module, 'ARMV7EM', 'VFPV3_D16', eabi=True)
    gnu = Path(module.tools({'root': ROOT})['armGnuBin'])
    work.mkdir(exist_ok=True, parents=True)
    with module.project_lock(work):
        report = dict(inputs={p.name: sha(p) for p in inputs})
        for name, opt in [('debug','-O-'), ('release','-O2')]:
            report[name] = build(gnu, rtl, opt, identity, work, probe, args.session)
            print(name, report[name]['bytes'], report[name]['binSha256'], report[name]['stop'])
        path = work/('write' if identity else 'read')/'verified.json'
        path.write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
