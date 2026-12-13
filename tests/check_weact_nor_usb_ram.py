"""Build and model read-only dual-LUN USB on H743. No physical I/O."""
import json
from pathlib import Path
import re
import struct
import subprocess
from check_weact_sd_ram import ROOT, HAL, BASE, OUTPUT, FPC, FLAGS, backend, ensure_compact_rtl, sha

WORK = ROOT/'build/weact-nor-usb'
PROBE = ROOT/'tests/fixtures/mini_h743_pascal/nor_usb_ram.pas'
from check_weact_sd_usb_ram import ENTRY, LINK
import check_weact_msc_storage as arm


def build(gnu, rtl, opt, *, reconnect=False):
    work = WORK.with_name(WORK.name+'-reconnect') if reconnect else WORK
    out = work/('release' if opt == '-O2' else 'debug')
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
        '-CX', '-FD'+str(gnu), '-XParm-none-eabi-', '-Fu'+str(rtl), '-Fu'+str(HAL), '-Fu'+str(arm.QSPI),
        *(['-dUSB_RECONNECT'] if reconnect else []), '-FU'+str(out), PROBE)
    names = ['nor_usb_ram','weact_nor_ro','weact_nor_storage','weact_msc_scsi',
             'weact_nor_session','weact_nor_bot','weact_nor_usb','stm32h7_usb_fs','quadspi','stm32h7xx_hal_qspi','stm32h7xx_hal_spi',
             'stm32h7xx_hal','stm32h743xx','stm32h7xx_hal_gpio','stm32h7xx_hal_rcc',
             'core_cm7','system_stm32h7xx']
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
    assert not any(any(part in k for part in ('W25Q','FLASH_ERASE','QSPI_TRANSMIT','QSPI_MEMORYMAPPED')) for k in symbols)
    cases = emulate(binary, symbols)
    return dict(emulated=True,cases=cases, binSha256=sha(out/'probe.bin'), bytes=len(binary), bssEnd=hex(symbols['__bss_end']),
                entry=hex(BASE), stop=hex(symbols['ProbeDone']), output=hex(OUTPUT), outputBytes=864 if reconnect else 448)


def machine(binary, symbols, base):
    cpu = arm.Uc(arm.UC_ARCH_ARM, arm.UC_MODE_THUMB | arm.UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(arm.UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(arm.RAM, 0x80000)
    if base == arm.FLASH:
        cpu.mem_map(base, 0x200000)
        start = symbols['_etext'] - base
        length = symbols['_edata'] - symbols['_data']
        assert 0 <= start <= start + length <= len(binary)
        cpu.mem_write(symbols['_data'], binary[start:start+length])
    else:
        assert base == BASE
    cpu.mem_write(base, binary)
    cpu.mem_map(0x1ff1e000,4096)
    cpu.mem_write(0x1ff1e800,struct.pack('<III',0x12345678,0xcafe0000,0xdeadbeef))
    cpu.reg_write(arm.UC_ARM_REG_XPSR, 1 << 24)
    return cpu


def emulate(binary, symbols, base=BASE):
    cpu = machine(binary, symbols, base)
    stop, buf = 0x24070000, 0x24060000
    reply, sent = [], []
    busy = False
    halted = set()
    reads = []
    sizes = [1024,2048]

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
        if op == 'USB_ENDPOINTHALTED':
            result = int(a in halted)
        if op == 'USB_SETENDPOINTHALT':
            if b:
                halted.add(a)
            else:
                halted.discard(a)
        if op == 'NORBLOCKS':
            result = sizes[a] if a < 2 else 0
        if op == 'NORREAD':
            assert a < 2 and b == sizes[a]-1 and c % 32 == 0
            reads.append((a,b))
            cpu.mem_write(c,bytes([a+7])*4096)
        if op == 'MSC_WRITEBLOCK':
            raise AssertionError('Write reached protected medium')
        cpu.reg_write(arm.REGS[0], result)
        cpu.reg_write(arm.UC_ARM_REG_PC, cpu.reg_read(arm.UC_ARM_REG_LR))

    for op in ('USB_INIT','USB_POLL','USB_REPLY','USB_SEND','USB_ISINBUSY','USB_ARMOUT',
               'USB_OPENDATAENDPOINT','USB_SETENDPOINTHALT','USB_ENDPOINTHALTED','NORREAD','NORBLOCKS','MSC_WRITEBLOCK','USB_CLOSEDATAENDPOINT'):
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
        cpu.emu_start(addr | 1,stop,count=100000)
        assert cpu.reg_read(arm.UC_ARM_REG_PC) == stop
        return cpu.reg_read(arm.REGS[0])

    def setup(req,val=0,length=0,index=0):
        cpu.mem_write(buf,struct.pack('<BBHHH',req>>8,req&255,val,index,length))
        call('USB_ONSETUP',buf)
        return reply[-1]

    def command(lun,cdb,length,incoming=True):
        sent.clear()
        cpu.mem_write(buf,struct.pack('<4sIIBBB16s',b'USBC',77,length,128 if incoming else 0,
                                      lun,len(cdb),cdb))
        call('USB_ONOUT',1,buf,31)

    def verify_reply(data=b'',residue=0,status=0):
        for _ in range((len(data)+63)//64+2):
            call('MSCUSBPOLL')
        assert b''.join(sent[:-1]) == data, (len(sent),len(data))
        assert sent[-1] == struct.pack('<4sIIB',b'USBS',77,residue,status)

    assert not call('MSCUSBSTART')
    call('USB_ONRESET')
    assert setup(0x8006,256,18)[8:12] == bytes.fromhex('83042a57')
    assert setup(0x8006,512,32)[14:17] == bytes.fromhex('080650')
    assert setup(0x8006,0x303,64)[2:].decode('utf-16le') == '06CACC99E897'
    assert setup(9,1)==b'' and setup(0xa1fe,0,1)==b'\1'
    for lun in (0,1):
        command(lun,bytes([0x12,1,128,0,16,0]),16)
        verify_reply(b'\0\x80\0\x0c'+(b'06' if lun==0 else b'07')+b'CACC99E897')
        command(lun,bytes([0x12,0,0,0,36,0]),36)
        name = b'SPI MSC' if lun == 0 else b'QSPI MSC'
        verify_reply(bytes.fromhex('000002021f000000')+b'WeAct   '+name.ljust(16)+b'0.01')
        command(lun,bytes([0x25,lun << 5])+bytes(8),8)
        verify_reply(struct.pack('>II',sizes[lun]-1,4096))
        command(lun,bytes([0x25])+bytes(9),8)
        verify_reply(struct.pack('>II',sizes[lun]-1,4096))
        command(lun,bytes([0x1a,0,0,0,4,0]),4)
        verify_reply(bytes([3,0,128,0]))
        cmd = struct.pack('>BBIBHB',0x28,0,sizes[lun]-1,0,1,0)
        command(lun,cmd,4096)
        call('MSCUSBPOLL')
        busy = True
        call('MSCUSBPOLL')
        assert len(sent)==1
        busy = False
        verify_reply(bytes([lun+7])*4096)
        command(lun,bytes([0x2a])+cmd[1:],4096,False)
        verify_reply(residue=4096,status=1)
        assert halted=={1} and setup(0x0201,index=1)==b'' and not halted
        for unit in (1-lun,lun):
            command(unit,bytes([3,0,0,0,18,0]),18)
            sense = bytearray.fromhex('700000000000000a00000000000000000000')
            if unit == lun:
                sense[2],sense[12] = 7,0x27
            verify_reply(bytes(sense))
    assert reads == [(0,1023),(1,2047)]
    for lun, flags in [(0,0x20),(1,0x40),(1,0x21)]:
        command(lun,bytes([0x25,flags])+bytes(8),8)
        call('MSCUSBPOLL')
        assert halted=={129} and not sent
        setup(0x0201,index=129)
        verify_reply(residue=8,status=1)
    command(2,bytes(6),0)
    call('MSCUSBPOLL')
    assert not sent and halted=={1,129}
    setup(0x21ff)
    for endpoint in (129,1):
        setup(0x0201,index=endpoint)
    assert not halted
    command(1,bytes(6),0)
    verify_reply()
    return dict(maxLun=1,readBlocks=reads,writeRejected=[0,1],resetRecovery=True)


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
