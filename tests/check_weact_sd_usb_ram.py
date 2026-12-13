"""Build a read-only 10 second SDHC to USB MSC probe in H743 SRAM. No SWD access."""
import json
from pathlib import Path
import re
import struct
import subprocess
from check_weact_sd_ram import ROOT, HAL, BASE, OUTPUT, FPC, FLAGS, backend, ensure_compact_rtl, sha

WORK = ROOT/'build/weact-sd-usb'
PROBE = ROOT/'tests/fixtures/mini_h743_pascal/sd_usb_ram.pas'
ENTRY = """.syntax unified
.thumb
.section .text.entry, "ax"
.global ProbeEntry
.thumb_func
ProbeEntry:
    cpsid i
    ldr sp, =0x24080000
    ldr r0, =__bss_start
    ldr r1, =__bss_end
    movs r2, #0
1:  cmp r0, r1
    bhs 2f
    str r2, [r0], #4
    b 1b
2:  ldr r0, =0xe000ed08
    ldr r1, =vectors
    str r1, [r0]
    dsb
    isb
    cpsie i
    ldr r0, =0x24060000
    bl ProbeUSB
    cpsid i
    ldr r0, =0xe000e010
    movs r1, #0
    str r1, [r0]
.global ProbeDone
.thumb_func
ProbeDone:
    bkpt #0
    b ProbeDone
.ltorg
.balign 1024
vectors:
    .word 0x24080000
    .word ProbeEntry
    .rept 13
    .word ProbeDone
    .endr
    .word Tick
    .rept 160
    .word ProbeDone
    .endr
"""
LINK = """ENTRY(ProbeEntry)
MEMORY { SRAM (rwx) : ORIGIN = 0x24010000, LENGTH = 0x50000 }
SECTIONS {
 .text : { KEEP(*(.text.entry)) *(.text .text.* .rodata .rodata.*) . = ALIGN(4); } > SRAM
 .data : { *(.data .data.*) . = ALIGN(4); } > SRAM
 .bss : { . = ALIGN(4); __bss_start = .; *(.bss .bss.* COMMON) . = ALIGN(4); __bss_end = .; } > SRAM
}
"""


def compile_image(gnu, rtl, opt, out, source, defines, usb_units):
    out.mkdir(exist_ok=True, parents=True)
    (out/'entry.s').write_text(ENTRY, encoding='ascii')
    (out/'ram.ld').write_text(LINK, encoding='ascii')

    def run(*cmd):
        result = subprocess.run(list(map(str, cmd)), cwd=out, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(result.stdout+result.stderr)
        return result.stdout

    def tool(name):
        return gnu/('arm-none-eabi-'+name+'.exe')

    run(FPC, '-n', '-B', '-Tembedded', '-CpARMV7EM', '-CfVFPV3_D16', '-CaEABI', opt,
        '-CX', '-FD'+str(gnu), '-XParm-none-eabi-', '-Fu'+str(rtl), '-Fu'+str(HAL),
        *defines, '-FU'+str(out), source)
    names = [source.stem, 'weact_sdmmc1', 'weact_sd_storage', 'weact_msc_scsi', 'weact_sd_session',
             'weact_sd_bot', *usb_units, 'stm32h7xx_hal', 'stm32h743xx',
             *(['stm32h7xx_hal_gpio','stm32h7xx_hal_rcc'] if usb_units else []), 'core_cm7', 'system_stm32h7xx']
    objects = [name+'.o' for name in names]
    run(tool('gcc'), *FLAGS, '-nostdlib', '-T', 'ram.ld', '-Wl,--gc-sections', 'entry.s',
        *objects, rtl/'system.o', '-o', 'probe.elf')
    run(tool('objcopy'), '-O', 'binary', 'probe.elf', 'probe.bin')
    listing = run(tool('objdump'), '-d', 'probe.elf')
    (out/'probe.disasm.txt').write_bytes(listing.encode('ascii'))
    raw = run(tool('nm'), '-n', 'probe.elf')
    (out/'probe.symbols.txt').write_bytes(raw.encode('ascii'))
    symbols = {k: int(v, 16) for v, k in re.findall(r'^([0-9a-f]{8}) [TtBbDd] (\S+)$', raw, re.M)}
    binary = (out/'probe.bin').read_bytes()
    assert len(binary) <= OUTPUT-BASE and len(binary)%4 == 0
    assert symbols['ProbeEntry'] == BASE and symbols['__bss_end'] <= OUTPUT
    assert symbols['vectors'] == BASE+1024
    assert struct.unpack_from('<I', binary, 1024+15*4)[0] == symbols['Tick'] | 1
    assert not any('W25Q' in k or 'FLASH_ERASE' in k for k in symbols)
    return binary, symbols


def build(gnu, rtl, opt, *, reconnect=False):
    work = WORK.with_name(WORK.name+'-reconnect') if reconnect else WORK
    out = work/('release' if opt == '-O2' else 'debug')
    binary, symbols = compile_image(gnu,rtl,opt,out,PROBE,['-dUSB_RECONNECT'] if reconnect else [],
                                    ['weact_sd_usb','stm32h7_usb_fs'])
    emulate(binary, symbols, "MSC" if reconnect else "SD")
    return dict(emulated=True, binSha256=sha(out/'probe.bin'), bytes=len(binary), bssEnd=hex(symbols['__bss_end']),
                entry=hex(BASE), stop=hex(symbols['ProbeDone']), output=hex(OUTPUT), outputBytes=864 if reconnect else 256)


def emulate(binary, symbols, prefix='SD'):
    import check_weact_msc_storage as arm
    cpu = arm.Uc(arm.UC_ARCH_ARM, arm.UC_MODE_THUMB | arm.UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(arm.UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(BASE, 0x70000)
    cpu.mem_write(BASE, binary)
    cpu.mem_map(0x1ff1e000,4096)
    cpu.mem_write(0x1ff1e800,struct.pack('<III',0x12345678,0xcafe0000,0xdeadbeef))
    cpu.reg_write(arm.UC_ARM_REG_XPSR, 1 << 24)
    stop, buf = 0x24070000, 0x24060000
    reply, sent = [], []
    busy = False

    def symbol(part):
        value, = [v for k, v in symbols.items() if k.split('_$$_')[-1].split('$')[0] == part]
        return value

    def stub(machine, pc, width, op):
        a,b,c = (cpu.reg_read(reg) for reg in arm.REGS[:3])
        result = 0
        if op == 'USB_REPLY':
            reply.append(bytes(cpu.mem_read(a, min(b,c))) if b and c else b'')
        if op == 'USB_SEND':
            assert a == 1 and c <= 64
            sent.append(bytes(cpu.mem_read(b,c)))
            result = 1
        if op == 'USB_ISINBUSY':
            result = int(busy)
        if op == 'USB_OPENDATAENDPOINT':
            assert a == 1 and b == 2
        if op == 'SDREAD':
            assert b == 7 and c % 32 == 0
            cpu.mem_write(c, bytes(range(256))*2)
            result = 1
        if op == 'SDWRITE':
            raise AssertionError('Write reached protected card')
        cpu.reg_write(arm.REGS[0], result)
        cpu.reg_write(arm.UC_ARM_REG_PC, cpu.reg_read(arm.UC_ARM_REG_LR))

    for op in ('USB_INIT','USB_POLL','USB_REPLY','USB_SEND','USB_ISINBUSY','USB_ARMOUT',
               'USB_OPENDATAENDPOINT','USB_SETENDPOINTHALT','USB_ENDPOINTHALTED','SDREAD','SDWRITE'):
        addr = symbol(op)
        cpu.hook_add(arm.UC_HOOK_CODE, stub, op, begin=addr, end=addr)

    def call(op,*args):
        addr = symbol(op)
        if op.startswith('USB_ON'):
            addr, = struct.unpack('<I',cpu.mem_read(addr,4))
            assert addr & 1
        for reg, value in zip(arm.REGS, args):
            cpu.reg_write(reg,value)
        cpu.reg_write(arm.UC_ARM_REG_SP, 0x24080000)
        cpu.reg_write(arm.UC_ARM_REG_LR, stop | 1)
        cpu.emu_start(addr | 1,stop,count=50000)
        assert cpu.reg_read(arm.UC_ARM_REG_PC) == stop
        return cpu.reg_read(arm.REGS[0])

    cpu.mem_write(buf+256, struct.pack('<II', 1, 1024))
    assert call('SDATTACH',buf+256,0)
    assert not call(prefix+'USBSTART')
    call('USB_ONRESET')
    for req, val, length in [(0x8006,256,18),(0x8006,512,32),(9,1,0),(0xa1fe,0,1)]:
        cpu.mem_write(buf,struct.pack('<BBHHH',req>>8,req&255,val,0,length))
        call('USB_ONSETUP',buf)
    assert reply[0][8:12] == bytes.fromhex('83042a57')
    assert reply[1][14:17] == bytes.fromhex('080650') and reply[2:] == [b'',b'\0']
    for page, data in [(0,bytes.fromhex('000000020080')), (0x80,b'\0\x80\0\x0c04CACC99E897')]:
        cmd = bytes([0x12,1,page,0,len(data),0])
        cpu.mem_write(buf, struct.pack('<4sIIBBB16s',b'USBC',77,len(data),128,0,6,cmd))
        call('USB_ONOUT',1,buf,31)
        for _ in range(3):
            call(prefix+'USBPOLL')
        assert sent == [data,struct.pack('<4sIIB',b'USBS',77,0,0)], sent
        sent.clear()
    for op in (0x28,0x2a):
        cmd = struct.pack('>BBIBHB',op,0,7,0,1,0)
        cpu.mem_write(buf, struct.pack('<4sIIBBB16s',b'USBC',77,512,128 if op == 0x28 else 0,0,10,cmd))
        call('USB_ONOUT',1,buf,31)
        call(prefix+'USBPOLL')
        if op == 0x28:
            busy = True
            call(prefix+'USBPOLL')
            assert len(sent) == 1
            busy = False
            for _ in range(9):
                call(prefix+'USBPOLL')
            assert b''.join(sent[:-1]) == bytes(range(256))*2
            assert sent[-1] == struct.pack('<4sIIB',b'USBS',77,0,0)
            sent.clear()
        else:
            assert sent == [struct.pack('<4sIIB',b'USBS',77,512,1)]


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    module = backend()
    rtl = ensure_compact_rtl(module, 'ARMV7EM', 'VFPV3_D16', eabi=True)
    gnu = Path(module.tools({'root': ROOT})['armGnuBin'])
    WORK.mkdir(exist_ok=True, parents=True)
    with module.project_lock(WORK):
        report = {}
        for name, opt in [('debug','-O-'), ('release','-O2')]:
            report[name] = build(gnu, rtl, opt)
            print(name, report[name])
        (WORK/'verified.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
