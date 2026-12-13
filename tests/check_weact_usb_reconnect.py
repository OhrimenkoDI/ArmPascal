"""Two USB enumerations per H743 SRAM run. Only builds and emulates, no SWD."""
import json
import re
from pathlib import Path
import struct
import check_weact_sd_usb_ram as sd
import check_weact_nor_usb_ram as nor
from check_weact_nor_usb_ram import arm, BASE, OUTPUT

WORK = sd.ROOT/'build/weact-usb-reconnect'


def test_cycle(folder, medium):
    listing = (folder/'probe.symbols.txt').read_text()
    symbols = {k:int(v,16) for v,k in re.findall(r'^([0-9a-f]{8}) [TtDdBb] (\S+)$', listing, re.M)}
    cpu = nor.machine((folder/'probe.bin').read_bytes(), symbols, BASE)
    cpu.mem_map(0x40080000, 0x1000)
    dctl = 0x40080804
    stop = 0x24070000
    events, packets, replies = [], [], []
    ticks = 0

    def symbol(name):
        addr, = [v for k,v in symbols.items() if k.split('_$$_')[-1].split('$')[0] == name]
        return addr

    def stub(machine, pc, width, name):
        nonlocal ticks
        a,b,c = (cpu.reg_read(reg) for reg in arm.REGS[:3])
        result = 0
        if name == 'HAL_GETTICK':
            ticks += 1000
            result = ticks
        elif name == 'HAL_DELAY':
            assert cpu.mem_read(dctl,4)[0] & 2
            events.append(a)
        elif name == 'USB_INIT':
            events.append('init')
            cpu.mem_write(dctl,bytes(4))
        elif name == 'USB_REPLY':
            replies.append(bytes(cpu.mem_read(a,min(b,c))) if b and c else b'')
        elif name == 'USB_SEND':
            assert a == 1 and c <= 64
            packets.append(bytes(cpu.mem_read(b,c)))
            result = 1
        elif name == 'SDREADBLOCKS':
            assert b==7 and c%32==0 and cpu.reg_read(arm.REGS[3])==7
            cpu.mem_write(c,b'S'*4096)
            result = 1
        elif name == 'NORREAD':
            assert a == 1 and b == 7
            cpu.mem_write(c,b'N'*4096)
        elif name == 'NORBLOCKS':
            result = 2048
        cpu.reg_write(arm.REGS[0],result)
        cpu.reg_write(arm.UC_ARM_REG_PC,cpu.reg_read(arm.UC_ARM_REG_LR))

    for name in ('HAL_GETTICK','HAL_DELAY','USB_INIT','USB_REPLY','USB_SEND','USB_POLL',
                 'USB_OPENDATAENDPOINT','USB_ARMOUT',*(('SDREADBLOCKS',) if medium == 'sd' else ('NORBLOCKS','NORREAD'))):
        address = symbol(name)
        cpu.hook_add(arm.UC_HOOK_CODE,stub,name,begin=address,end=address)

    def call(name,*args):
        pc = symbol(name)
        if name.startswith('USB_ON'):
            pc, = struct.unpack('<I',cpu.mem_read(pc,4))
            assert pc & 1
        for reg, value in zip(arm.REGS,args):
            cpu.reg_write(reg,value)
        cpu.reg_write(arm.UC_ARM_REG_SP,0x24080000)
        cpu.reg_write(arm.UC_ARM_REG_LR,stop|1)
        cpu.emu_start(pc|1,stop,count=200000)
        assert cpu.reg_read(arm.UC_ARM_REG_PC)==stop
        return cpu.reg_read(arm.REGS[0])

    def setup(req,val=0,size=0):
        cpu.mem_write(OUTPUT,struct.pack('<BBHHH',req>>8,req&255,val,0,size))
        call('USB_ONSETUP',OUTPUT)
        return replies[-1]

    def command(tag, cdb, count):
        cbw = struct.pack('<4sIIBBB16s',b'USBC',tag,count,128,lun,len(cdb),cdb)
        cpu.mem_write(OUTPUT,cbw)
        call('USB_ONOUT',1,OUTPUT,31)
        call('MSCUSBPOLL')

    call('RECONNECT',OUTPUT)
    words = struct.unpack('<216I',cpu.mem_read(OUTPUT,864))
    assert events == ['init',2000,'init'] and words[:2] == (0x52454332,0)
    for offset in (8,112):
        assert words[offset]==6000 and words[offset+2]&2
    lun, size = (0,512) if medium=='sd' else (1,4096)
    if not lun:
        cpu.mem_write(OUTPUT+1024,struct.pack('<II',1,1024))
        assert call('SDATTACH',OUTPUT+1024,0)
    for method in ('bus','disconnect'):
        packets.clear()
        assert call('MSCUSBSTART') == 0
        call('USB_ONRESET')
        assert setup(9,1)==b''
        blocks = 1 if lun else 8
        command(101,struct.pack('>BBIBHB',0x28,0,7,0,blocks,0),size*blocks)
        assert packets == [(b'S' if not lun else b'N')*64]
        # Abort after the first packet was queued and before acknowledgement.
        if method=='disconnect':
            call('MSCUSBSTOP')
            assert cpu.mem_read(dctl,4)[0] & 2
            assert call('MSCUSBSTART') == 0
        call('USB_ONRESET')
        assert setup(0x8008,0,1)==b'\0'
        call('MSCUSBPOLL')
        assert setup(9,1)==b'' and setup(0xa1fe,0,1)==bytes([lun])
        call('MSCUSBPOLL')
        assert len(packets)==1
        command(202,bytes([0x25])+bytes(9),8)
        call('MSCUSBPOLL')
        call('MSCUSBPOLL')
        assert packets[1:]==[struct.pack('>II',2047 if lun else 1023,size),
                             struct.pack('<4sIIB',b'USBS',202,0,0)]
        call('MSCUSBSTOP')
    return dict(passes=2, pauseMs=2000, interruptedBlocks=blocks, interruptedRead=['busReset','disconnect'])


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    module = sd.backend()
    rtl = sd.ensure_compact_rtl(module,'ARMV7EM','VFPV3_D16',eabi=True)
    gnu = Path(module.tools({'root': sd.ROOT})['armGnuBin'])
    WORK.mkdir(exist_ok=True,parents=True)
    with module.project_lock(WORK):
        report = {}
        for medium, driver in [('sd',sd),('nor',nor)]:
            for profile, opt in [('debug','-O-'),('release','-O2')]:
                item = driver.build(gnu,rtl,opt,reconnect=True)
                folder = driver.WORK.with_name(driver.WORK.name+'-reconnect')/profile
                item['reconnect'] = test_cycle(folder,medium)
                report[medium+'-'+profile] = item
                print(medium,profile,item['bytes'],item['binSha256'])
        (WORK/'verified.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
