"""Measure READ(10) and SD intervals in saved H743 captures. No device I/O."""
import json
from pathlib import Path
import re
import struct
import sys

import check_weact_sd_usb_ram as sd
from check_weact_nor_usb_ram import arm, machine, BASE, OUTPUT
from check_weact_usb_capture import verify
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE

WORK = sd.ROOT/'build/weact-sd-usb-timing'
SD = 0x52007000
DWT = 0xe0001000
CLOCK = 64000000


def decode(raw, session, group):
    if not __debug__:
        raise RuntimeError('Assertions required')
    words = struct.unpack('<400I',raw)
    magic, width, n, errors, tick, bus, cache, rcc = words[:8]
    assert magic==0x54494d31 and width==group and group in (1,8)
    assert 0<n<=128 and not errors and n==session['reads']
    assert tick==63999 and bus==0x4002 and not (cache&0x30000 or rcc&0x38)
    assert not any(words[16+3*n:])
    rows = [words[i:i+3] for i in range(16,16+3*n,3)]
    groups = [0]*8
    for blocks,cycles,medium in rows:
        assert 0<blocks<=65535 and 0<medium<cycles
        full,tail = divmod(blocks,group)
        groups[group-1] += full
        if tail:
            groups[tail-1] += 1
    assert tuple(groups)==words[8:16]
    assert sum(r[0] for r in rows)*512==session['readBytes']
    assert sum(r[1] for r in rows)<=(session['durationMs']+1)*(CLOCK//1000)
    return dict(cmd17=groups[0],cmd18=sum(groups[1:]),groups=groups,
                columns=['sectors','read10Cycles','cardCycles'],rows=rows)


def capture(path):
    item = verify(path,timing=True)
    raw = (path/'result.bin').read_bytes()
    item['group'] = json.loads((path/'usb.json').read_bytes())['group']
    for i,session in enumerate(item['sessions']):
        session.update(decode(raw[864+i*1600:2464+i*1600],session,item['group']))
    return item


def summarize(items):
    result = {}
    for key in sorted({i['profile']+str(i['group']) for i in items}):
        sessions = [s for i in items if i['profile']+str(i['group'])==key for s in i['sessions']]
        rows = [r for s in sessions for r in s['rows']]
        entry = {k:sum(s[k] for s in sessions) for k in ('commands','good','reads','readBytes','cmd17','cmd18')}
        for blocks in [0,*sorted({r[0] for r in rows})]:
            sample = [r for r in rows if not blocks or r[0]==blocks]
            total = sum(r[1] for r in sample)
            medium = sum(r[2] for r in sample)
            kib = sum(r[0] for r in sample)/2
            entry[str(blocks) if blocks else 'all'] = dict(n=len(sample),
                read10KiBps=round(CLOCK*kib/total,2),cardKiBps=round(CLOCK*kib/medium,2),
                cardPercent=round(100*medium/total,2))
        result[key]=entry
    return result


def emulate(binary,symbols,group):
    cpu = machine(binary,symbols,BASE)
    for addr in [0xe000e000,DWT,SD,0x58024000,0x40080000]:
        cpu.mem_map(addr,4096)
    stop = 0x24070000
    sent, requests = [], []
    ticks = 0xfffffe00

    def get(addr):
        return int.from_bytes(cpu.mem_read(addr,4),'little')

    def put(addr,value):
        cpu.mem_write(addr,struct.pack('<I',value&0xffffffff))

    def counter(machine,access,addr,width,value,data):
        nonlocal ticks
        ticks += 256
        put(addr,ticks)

    def issue(machine,access,addr,width,value,data):
        op = value&63
        assert op in (13,17,18,12)
        put(SD+16,op)
        put(SD+20,0x900)
        put(SD+0x34,64)
        if op in (17,18):
            lba = get(SD+8)
            blocks = get(SD+0x28)//512
            assert op==(17 if blocks==1 else 18)
            assert get(SD+0x2c)==0x92 and get(SD+0x50)==1
            ptr = get(SD+0x58)
            assert ptr%32==0 and BASE+len(binary)<=ptr<=symbols['__bss_end']-blocks*512
            cpu.mem_write(ptr,b''.join(bytes([b])*512 for b in range(lba,lba+blocks)))
            requests.append((lba,blocks))
            put(SD+0x34,0x140)

    def symbol(name):
        addr, = [v for k,v in symbols.items() if k.split('_$$_')[-1].split('$')[0]==name]
        return addr

    def stub(machine,pc,width,name):
        a,b,c = (cpu.reg_read(reg) for reg in arm.REGS[:3])
        if name=='USB_SEND':
            assert a==1 and c<=64
            sent.append(bytes(cpu.mem_read(b,c)))
        cpu.reg_write(arm.REGS[0],int(name=='USB_SEND'))
        cpu.reg_write(arm.UC_ARM_REG_PC,cpu.reg_read(arm.UC_ARM_REG_LR))

    def call(name,*args):
        pc = symbol(name)
        if name.startswith('USB_ON'):
            pc = get(pc)
            assert pc&1
        for reg,value in zip(arm.REGS,args):
            cpu.reg_write(reg,value)
        cpu.reg_write(arm.UC_ARM_REG_SP,0x24080000)
        cpu.reg_write(arm.UC_ARM_REG_LR,stop|1)
        cpu.emu_start(pc|1,stop,count=100000)
        assert cpu.reg_read(arm.UC_ARM_REG_PC)==stop,name
        return cpu.reg_read(arm.REGS[0])

    for name in ('USB_INIT','USB_REPLY','USB_SEND','USB_POLL','USB_ISINBUSY',
                 'USB_OPENDATAENDPOINT','USB_ARMOUT','USB_ENDPOINTHALTED'):
        addr = symbol(name)
        cpu.hook_add(arm.UC_HOOK_CODE,stub,name,begin=addr,end=addr)
    cpu.hook_add(UC_HOOK_MEM_READ,counter,begin=DWT+4,end=DWT+4)
    cpu.hook_add(UC_HOOK_MEM_WRITE,issue,begin=SD+12,end=SD+12)
    put(SD+4,0x4002)
    put(0xe000e014,63999)
    cpu.mem_write(OUTPUT+4096,struct.pack('<II',1,1024))
    assert call('SDATTACH',OUTPUT+4096,0)
    call('TIMINGRESET')
    assert call('MSCUSBSTART')==0
    call('USB_ONRESET')
    cpu.mem_write(OUTPUT,struct.pack('<BBHHH',0,9,1,0,0))
    call('USB_ONSETUP',OUTPUT)
    for n in (10,1):
        cmd = struct.pack('>BBIBHB',0x28,0,7,0,n,0)
        cpu.mem_write(OUTPUT,struct.pack('<4sIIBBB16s',b'USBC',77,512*n,128,0,10,cmd))
        call('USB_ONOUT',1,OUTPUT,31)
        for _ in range(8*n+2):
            call('MSCUSBPOLL')
        assert b''.join(sent[:-1])==b''.join(bytes([b])*512 for b in range(7,7+n))
        assert sent[-1]==struct.pack('<4sIIB',b'USBS',77,0,0)
        sent.clear()
    call('TIMINGSAVE',OUTPUT)
    raw = bytes(cpu.mem_read(OUTPUT,1600))
    session = dict(reads=2,readBytes=11*512,durationMs=6000)
    result = decode(raw,session,group)
    assert result['rows']==[(10,256*(1+2*len(requests[:-1])),256*len(requests[:-1])),(1,768,256)]
    assert requests==([(7,8),(15,2)] if group==8 else [(i,1) for i in range(7,17)])+[(7,1)]
    for index in (0,1,2,3,4,5,8,16,19,399):
        corrupt = bytearray(raw)
        corrupt[4*index] ^= 1
        try:
            decode(corrupt,session,group)
        except AssertionError:
            continue
        raise AssertionError(index)
    return requests


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    if len(sys.argv)>1:
        print(json.dumps(summarize([capture(Path(p)) for p in sys.argv[1:]]),indent=2))
        return
    module = sd.backend()
    rtl = sd.ensure_compact_rtl(module,'ARMV7EM','VFPV3_D16',eabi=True)
    gnu = Path(module.tools({'root':sd.ROOT})['armGnuBin'])
    WORK.mkdir(exist_ok=True,parents=True)
    report = {}
    with module.project_lock(WORK):
        for profile,opt in [('release','-O2'),('debug','-O-')]:
            for group in (1,8):
                name = profile+str(group)
                out = WORK/name
                flags = ['-dUSB_RECONNECT','-dSD_USB_TIMING','-Fu'+str(sd.PROBE.parent)]
                if group==1:
                    flags.append('-dSD_BOT_SINGLE')
                binary,symbols = sd.compile_image(gnu,rtl,opt,out,sd.PROBE,flags,
                    ['weact_sd_usb','stm32h7_usb_fs','sd_usb_timing'])
                listing = (out/'probe.disasm.txt').read_text()
                assert re.search(r'mov(?:s|\.w)\s+r1, #0\n[^\n]*\bbl\s+\w+ <WEACT_SD_STORAGE_\$\$_SDATTACH\$',listing)
                assert any('SDREADBLOCKS' in k for k in symbols)==(group==8)
                requests = emulate(binary,symbols,group)
                report[name]=dict(emulated=requests,binSha256=sd.sha(out/'probe.bin'),bytes=len(binary),
                    bssEnd=hex(symbols['__bss_end']),entry=hex(BASE),stop=hex(symbols['ProbeDone']),
                    output=hex(OUTPUT),outputBytes=4064)
                print(name,report[name]['binSha256'],len(binary),flush=True)
        (WORK/'verified.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__=='__main__':
    main()
