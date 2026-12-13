"""Build and model read-only WeAct SPI and QUADSPI probes. No physical I/O."""
import json
from pathlib import Path
import re
import struct
import subprocess
from check_weact_sd_ram import ROOT, HAL, BASE, OUTPUT, FPC, FLAGS, backend, ensure_compact_rtl, sha

WORK = ROOT/'build/weact-nor-ro'
PROBE = ROOT/'tests/fixtures/mini_h743_pascal/nor_ro_ram.pas'
from check_weact_sd_usb_ram import ENTRY, LINK
import check_weact_msc_storage as arm
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from check_weact_msc_mmio import SPI, QSPI, CS, SIZE


def compile_probe(gnu, rtl, opt, work, source, entry, extra=()):
    out = work/('release' if opt == '-O2' else 'debug')
    out.mkdir(exist_ok=True, parents=True)
    (out/'entry.s').write_text(ENTRY.replace("ProbeUSB",entry), encoding='ascii')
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
        '-FU'+str(out), source)
    names = [source.stem,*extra,'weact_nor_ro','quadspi','stm32h7xx_hal_qspi','stm32h7xx_hal_spi',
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
    return out, binary, symbols


def build(gnu, rtl, opt):
    out, binary, symbols = compile_probe(gnu,rtl,opt,WORK,PROBE,'ProbeNOR')
    code = (out/'probe.disasm.txt').read_text()
    payload = code.split('<WEACT_NOR_RO_$$_READPAYLOAD$',1)[1].split('\n\n',1)[0]
    assert 'WAITSPI' not in payload and 'HAL_GETTICK' in payload
    for op, insn in [('SPI_READBYTE','ldrb'),('SPI_WRITEBYTE','strb')]:
        assert op in payload
        assert re.search(r'^\w+ <STM32H7XX_HAL_SPI_\$\$_'+op+r'[^>]+>:\n[^\n]*\b'+insn+r'\b',code,re.M)
    cases = emulate(binary, symbols)
    return dict(cases=cases, binSha256=sha(out/'probe.bin'), bytes=len(binary), bssEnd=hex(symbols['__bss_end']),
                entry=hex(BASE), stop=hex(symbols['ProbeDone']), output=hex(OUTPUT), outputBytes=128)


def emulate(binary, symbols):
    return [scenario(binary,symbols,case) for case in ('normal','puya','unknown','busy','latch','timeout','mismatch',
            'delayed','rx_timeout','tx_timeout','eot_timeout','overrun','mode_fault','frame_error',
            'qdelay','qshort','qtimeout','qerror','qlate','qextra','qcomplete')]


def scenario(binary,symbols,case):
    cpu = arm.Uc(arm.UC_ARCH_ARM, arm.UC_MODE_THUMB | arm.UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(arm.UC_CPU_ARM_CORTEX_M7)
    rcc = 0x58024400
    for start,length in [(BASE,0x70000),(SPI,4096),(QSPI,4096),
                         (0x58020000,0x6000),(0xe000e000,0x2000)]:
        cpu.mem_map(start,length)
    cpu.mem_write(BASE,binary)
    cpu.reg_write(arm.UC_ARM_REG_XPSR,1 << 24)
    tick = symbols['U_$STM32H7XX_HAL_$$_UWTICK']
    ids = [bytes.fromhex('ef4016'),bytes.fromhex('ef6018')]
    if case == 'puya':
        ids = [bytes.fromhex('852017')]*2
    if case == 'unknown':
        ids = [bytes.fromhex('852018'),bytes.fromhex('ef4019')]
    status = {'busy':1,'latch':2}.get(case,0)
    traces = [[],[]]
    addresses = [[],[]]
    tx = bytearray()
    frames = 0
    selected = False
    incoming = bytearray()
    peak = polls = 0
    errors = {'rx_timeout':3,'tx_timeout':3,'eot_timeout':3,'overrun':1,'mode_fault':1,'frame_error':1}
    qfail = {'qshort':1,'qtimeout':3,'qerror':1,'qlate':1,'qextra':1,'qcomplete':3}
    qavailable = qwords = qpolls = aborts = 0
    unaligned = False
    op = index = base = mode = count = 0
    ticks = 0
    last = [(1 << chip[2])-SIZE for chip in ids]

    def word(addr):
        return struct.unpack('<I',cpu.mem_read(addr,4))[0]

    def put(addr,value):
        cpu.mem_write(addr,struct.pack('<I',value))

    def advance(machine,access,addr,w,v,_):
        nonlocal ticks
        if addr == tick:
            ticks += 1
            # A delayed-ready poll does not itself cost one millisecond.
            put(tick,ticks//100 if case in ('delayed','qdelay') else ticks)
        elif word(rcc) & 0x1000000:
            put(rcc,word(rcc) | 0x2000000)

    def data(lun,opcode,addr,i):
        if opcode == 0x9f:
            return ids[lun][i]
        if opcode == 5:
            assert i == 0
            return status
        assert opcode == 3 and addr in (0,last[lun]) and 0 <= i < SIZE
        if i == 0:
            addresses[lun].append(addr)
        x = (lun*41 + (addr >> 12) + i*11 + (i >> 8)) & 255
        return x ^ int(case == 'mismatch' and len(addresses[lun]) == 2 and i == SIZE-1)

    def spi(machine,access,addr,width,value,_):
        nonlocal frames,selected,peak,polls
        if addr == CS:
            assert value in (64,64 << 16)
            if value != 64:
                assert not selected
                selected = True
                tx.clear()
            elif selected:
                if case != 'timeout' and case not in errors:
                    assert len(tx) == frames and not incoming, (case,len(tx),frames,len(incoming),ticks)
                incoming.clear()
                selected = False
            return
        offset = addr-SPI
        assert width == (1 if offset in (0x20,0x30) else 4)
        if access == UC_MEM_READ:
            if offset == 0x14:
                polls += 1
                flags = (2 if len(tx)<frames else 8) | int(bool(incoming))
                if case=='timeout':
                    flags = 0
                elif frames==SIZE+4 and len(tx)>=8:
                    if case=='rx_timeout':
                        flags &= ~1
                    elif case=='tx_timeout':
                        flags &= ~2
                    elif case=='eot_timeout':
                        flags &= ~8
                    elif case=='delayed':
                        # TX and RX readiness can arrive independently.
                        if polls % 9 not in (0,1,2,3,4):
                            flags &= ~1
                        if polls % 13 == 0:
                            flags &= ~2
                    else:
                        flags |= {'overrun':64,'mode_fault':512,'frame_error':256}.get(case,0)
                put(addr,flags)
            if offset == 0x30:
                assert incoming and word(SPI+0x14)&1
                cpu.mem_write(addr,bytes([incoming.pop(0)]))
        elif offset == 4:
            frames = value
        elif offset == 0x20:
            assert selected and len(incoming)<4 and len(tx)<frames and word(SPI+0x14)&2
            tx.append(value)
            if len(tx) == 1:
                assert value in (3,5,0x9f)
                traces[0].append(value)
            header = 4 if tx[0]==3 else 1
            reply = 255
            if len(tx)>header:
                assert value==255
                reply = data(0,tx[0],int.from_bytes(tx[1:header],'big'),len(tx)-header-1)
            incoming.append(reply)
            peak = max(peak,len(incoming))

    def quad(machine,access,addr,width,value,_):
        nonlocal op,index,base,mode,count,qavailable,qwords,qpolls,aborts
        offset = addr-QSPI
        block = op==3 and mode==1
        assert width == ((4 if block and not unaligned else 1) if offset==0x20 else 4)
        if access == UC_MEM_READ:
            if offset == 8 and block:
                qpolls += 1
                remaining = count-index
                qavailable = min(32,remaining)
                flags = 2 if remaining<=32 else 4
                if case=='qdelay' and remaining and qpolls%3:
                    qavailable,flags = 15,0
                if case=='qtimeout' and index==16:
                    qavailable,flags = 0,32
                if case=='qshort' and remaining==16:
                    qavailable,flags = 15,2
                if case=='qerror' and index==32:
                    flags |= 1 | 32
                if remaining==0:
                    if case=='qlate':
                        flags |= 1
                    if case=='qextra':
                        qavailable = 1
                    if case=='qcomplete':
                        flags = 32
                put(addr,flags | (qavailable<<8))
            if offset == 0x20:
                assert mode==1 and index+width<=count
                if block:
                    assert width<=qavailable
                    qavailable -= width
                    if width==4:
                        qwords += 1
                cpu.mem_write(addr,bytes(data(1,op,base,index+j) for j in range(width)))
                index += width
            return
        assert offset != 0x20, 'Unexpected QSPI TX data'
        if offset == 0 and value&2:
            aborts += 1
            mode = 0
            put(QSPI+8,2)
        if offset == 12 and block and value==2:
            assert index==count and case not in qfail
            mode = 0
            put(QSPI+8,0)
        if offset == 0x10:
            count = value+1
        elif offset == 0x14:
            op,mode = value & 255,(value>>26)&3
            assert op in (3,5,0x9f) and mode <= 1
            assert (value & 0x03ffffff)==0x01000100 | (0x2400 if op==3 else 0) | op
            if mode==1:
                traces[1].append(op)
                index = 0
            put(QSPI+8,0 if case=='timeout' else 6)
        elif offset == 0x18:
            base = value

    put(rcc,5)
    for address,callback in [(SPI,spi),(QSPI,quad)]:
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,callback,begin=address,end=address+0x34)
    cpu.hook_add(UC_HOOK_MEM_WRITE,spi,begin=CS,end=CS+3)
    for addr in [tick,rcc]:
        cpu.hook_add(UC_HOOK_MEM_READ,advance,begin=addr,end=addr+3)
    # Seed MODER with non-default values to catch changes to unrelated pins.
    ports = [0x58020000+i*1024 for i in range(5)]
    pins = [[],[2,3,4,6],[],[6,7,11,12,13],[2]]
    for port in ports:
        put(port,0xffffffff)
    cpu.emu_start(BASE|1,symbols['ProbeDone'],count=22000000)
    assert cpu.reg_read(arm.UC_ARM_REG_PC)==symbols['ProbeDone'] and not selected
    assert cpu.reg_read(arm.UC_ARM_REG_SP)==0x24080000
    for port,allowed in zip(ports,pins):
        mask = sum(3<<(2*i) for i in allowed)
        assert word(port) | mask == 0xffffffff
    w = struct.unpack('<32I',cpu.mem_read(OUTPUT,128))
    assert w[:2] == (0x524f3036,0),w
    for lun in range(2):
        part = w[4+14*lun:18+14*lun]
        if lun==0 and case in errors:
            assert part[0] == 0 and not part[3] and part[4]==errors[case],part
            assert traces[0]==[0x9f,5,5,3] and addresses[0]==[0]
            assert word(SPI)==0x1000 and word(SPI+8)==0x10000007
            continue
        if lun==1 and case in qfail:
            assert part[0]==0 and not part[3] and part[4]==qfail[case],part
            assert traces[1]==[0x9f,5,5,3] and addresses[1]==[0]
            if case in ('qtimeout','qcomplete'):
                assert aborts==1
            continue
        if case in ('normal','puya','mismatch','delayed','qdelay') or case in errors or case in qfail:
            assert part[:3] == (0,int.from_bytes(ids[lun],'big'),last[lun]//SIZE+1),part
            assert part[3] == (case!='mismatch')
            assert addresses[lun] == ([0,0,last[lun],last[lun]] if case!='mismatch' else [0,0])
            assert traces[lun]==[0x9f,5]+[5,3]*len(addresses[lun])
            if case!='mismatch':
                for j,addr in [(6,0),(10,last[lun])]:
                    h = 0x811c9dc5
                    for i in range(SIZE):
                        v = (lun*41+(addr>>12)+i*11+(i>>8)) & 255
                        h = (h^v)*16777619 & 0xffffffff
                    assert part[j]==h and part[j+1]==1
        else:
            assert part[0] == {'timeout':3,'unknown':1,'busy':2,'latch':2}[case],part
            assert not part[2] and not part[3] and not addresses[lun]
    if case in ('delayed','rx_timeout'):
        assert peak == 4
    if case in ('normal','puya','qdelay'):
        assert qwords==4*SIZE//4 and not aborts
    if case=='puya':
        # The public block type permits byte alignment. Preserve both guards.
        unaligned = True
        buf = OUTPUT+256
        cpu.mem_write(buf,b'!'*(SIZE+2))
        for reg,value in zip(arm.REGS,[1,0,buf+1]):
            cpu.reg_write(reg,value)
        addr, = [v for k,v in symbols.items() if '_$$_NORREAD$' in k]
        cpu.reg_write(arm.UC_ARM_REG_LR,symbols['ProbeDone']|1)
        cpu.emu_start(addr|1,symbols['ProbeDone'],count=2000000)
        assert cpu.reg_read(arm.UC_ARM_REG_PC)==symbols['ProbeDone'] and cpu.reg_read(arm.REGS[0])==0
        assert cpu.mem_read(buf,SIZE+2)==b'!'+bytes((41+i*11+(i>>8))&255 for i in range(SIZE))+b'!'
    return dict(case=case,opcodes=traces,maxInFlight=peak,qspiWordReads=qwords)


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
            print(name, report[name]['binSha256'], len(report[name]['cases']))
        (WORK/'verified.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
