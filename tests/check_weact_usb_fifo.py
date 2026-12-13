"""Verify the copied USB FS driver on linked Cortex-M7 images. No SWD access."""
import argparse
import json
from pathlib import Path
import re
import struct
import sys
from unittest.mock import patch

import check_weact_sd_usb_ram as sd
import check_weact_nor_usb_ram as nor
from check_weact_usb_reconnect import test_cycle
import check_weact_sd_usb_timing as timing
from check_weact_nor_usb_ram import arm, machine, BASE, OUTPUT
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE

sys.path.insert(0,str(sd.ROOT/'tools'))
import build_weact_usb_fifo as fifo

USB = 0x40080000
SRC = 0x24058000
STOP = 0x24070000


def check(image,symbols,base,fast):
    cpu = machine(image,symbols,base)
    cpu.mem_map(USB,0x3000)
    entry, = [v for k,v in symbols.items() if '_$$_USB_SEND$' in k]
    busy, = [v for k,v in symbols.items() if k.endswith('_$$_INBUSY')]
    pattern = bytes((n*47+29)%256 for n in range(72))
    cpu.mem_write(SRC,pattern)
    writes, reads, trace = [], [], []

    def store(machine,access,addr,width,value,data):
        assert width==4
        writes.append((addr,value&0xffffffff))

    def load(machine,access,addr,width,value,data):
        reads.append((addr,width))

    def step(machine,addr,width,data):
        trace.append(addr)

    cpu.hook_add(UC_HOOK_MEM_WRITE,store,begin=USB,end=USB+0x2fff)
    cpu.hook_add(UC_HOOK_MEM_READ,load,begin=SRC-32,end=SRC+127)

    def send(ep,ptr,n):
        writes.clear()
        reads.clear()
        for reg,arg in zip(arm.REGS,(ep,ptr,n)):
            cpu.reg_write(reg,arg)
        cpu.reg_write(arm.UC_ARM_REG_SP,arm.RAM+0x80000)
        cpu.reg_write(arm.UC_ARM_REG_LR,STOP|1)
        cpu.emu_start(entry|1,STOP,count=10000)
        assert cpu.reg_read(arm.UC_ARM_REG_PC)==STOP
        assert cpu.reg_read(arm.UC_ARM_REG_SP)==arm.RAM+0x80000
        return cpu.reg_read(arm.REGS[0])

    def init(ep,flags=0,space=16):
        cpu.mem_write(busy,bytes(2))
        cpu.mem_write(USB+0x900+ep*32,struct.pack('<I',flags))
        cpu.mem_write(USB+0x918+ep*32,struct.pack('<I',0xaaaa0000|space))

    good = rejected = 0
    for ep in (0,1):
        reg = USB+0x900+ep*32
        port = USB+0x1000*(ep+1)
        for n in range(65):
            for shift in range(4):
                init(ep,0x08008000,(n+3)//4)
                ptr = SRC+shift
                if ep==1 and n==64 and shift==0:
                    hook = cpu.hook_add(arm.UC_HOOK_CODE,step)
                assert send(ep,ptr,n)==1
                if ep==1 and n==64 and shift==0:
                    cpu.hook_del(hook)
                assert cpu.mem_read(busy+ep,1)==b'\1'
                data = pattern[shift:shift+n]+bytes((-n)%4)
                fifo_words = [(port,x[0]) for x in struct.iter_unpack('<I',data)]
                assert writes==[(reg+16,(1<<19)|n),(reg,0x84008000),*fifo_words],(ep,n,shift,writes)
                width = 4 if fast and n==64 and shift==0 else 1
                assert reads==[(ptr+i,width) for i in range(0,n,width)],(ep,n,shift,reads)
                good += 1
        init(ep)
        assert send(ep,0,0) and not reads and len(writes)==2
        good += 1
        assert not send(ep,SRC,64) and not writes and not reads
        rejected += 1
        for flags,space,n,ptr in ((0,15,64,SRC),(0,15,61,SRC),(1<<31,16,64,SRC),
                                 (1<<21,16,64,SRC),(0,64,65,SRC),(0,16,1,0)):
            init(ep,flags,space)
            assert not send(ep,ptr,n) and not writes and not reads
            assert not any(cpu.mem_read(busy,2))
            rejected += 1
    for ep in (2,255):
        assert not send(ep,SRC,64) and not writes and not reads
        rejected += 1
    assert cpu.mem_read(SRC,len(pattern))==pattern and trace
    return dict(valid=good,rejected=rejected,send=hex(entry),instructions64=len(trace))


def native(hal):
    results = []
    for project in fifo.EXAMPLES:
        for target in fifo.mini.H7_TARGETS:
            for profile in ('release','debug'):
                out = fifo.build(hal,project,target,profile)
                result = json.loads((out/'build-result.json').read_bytes())
                listing = (out/'arm_pascal.symbols.txt').read_text()
                symbols = {k:int(v,16) for v,k in re.findall(r'^([0-9a-f]{8}) [TtDdBb] (\S+)$',listing,re.M)}
                test = check((out/'arm_pascal.bin').read_bytes(),symbols,arm.FLASH,True)
                results.append(dict(project=project,target=target,profile=profile,
                    flashBytes=result['flashBytes'],staticRamBytes=result['staticRamBytes'],
                    binSha256=result['sha256'],fifo=test))
    (fifo.WORK/'native.json').write_bytes((json.dumps(results,indent=2)+'\n').encode())


def probes(hal):
    module = sd.backend()
    rtl = sd.ensure_compact_rtl(module,'ARMV7EM','VFPV3_D16',eabi=True)
    gnu = Path(module.tools({'root':sd.ROOT})['armGnuBin'])
    report = {}
    # Pin the current unmodified HAL builds independently of the FIFO patch.
    # Rebuild with check_weact_sd_usb_timing.py after a reviewed driver change.
    baseline = json.loads((sd.ROOT/'reports/weact-sd-write-usb-baseline.json').read_bytes())
    assert sd.sha(sd.HAL/'weact_sdmmc1.pas') == baseline['driverSha256']
    for profile,opt in [('release','-O2'),('debug','-O-')]:
        name = profile+'8'
        row = {}
        for fast in (False,True):
            out = fifo.WORK/(name if fast else name+'-original')
            flags = ['-dUSB_RECONNECT','-dSD_USB_TIMING','-Fu'+str(sd.PROBE.parent)]
            with patch.object(sd,'HAL',hal if fast else sd.HAL):
                image,symbols = sd.compile_image(gnu,rtl,opt,out,sd.PROBE,flags,
                    ['weact_sd_usb','stm32h7_usb_fs','sd_usb_timing'])
            listing = (out/'probe.disasm.txt').read_text()
            assert re.search(r'mov(?:s|\.w)\s+r1, #0\n[^\n]*\bbl\s+\w+ <WEACT_SD_STORAGE_\$\$_SDATTACH\$',listing)
            result = check(image,symbols,BASE,fast)
            digest = sd.sha(out/'probe.bin')
            if not fast:
                assert digest==baseline['builds'][name]['binSha256']
                row['original']=result
                row['originalSha256']=digest
            else:
                assert result['instructions64']<row['original']['instructions64']
                requests = timing.emulate(image,symbols,8)
                row.update(emulated=requests,binSha256=digest,bytes=len(image),fifo=result,
                           bssEnd=hex(symbols['__bss_end']),entry=hex(BASE),stop=hex(symbols['ProbeDone']),
                           output=hex(OUTPUT),outputBytes=4064)
        report[name]=row
        print(name,row,flush=True)
        with patch.object(nor,'HAL',hal), patch.object(nor,'WORK',fifo.WORK/'nor'):
            item = nor.build(gnu,rtl,opt,reconnect=True)
        folder = fifo.WORK/'nor-reconnect'/profile
        listing = (folder/'probe.symbols.txt').read_text()
        symbols = {k:int(v,16) for v,k in re.findall(r'^([0-9a-f]{8}) [TtDdBb] (\S+)$',listing,re.M)}
        assert not any('SDWRITE' in k or 'NORWRITE' in k or 'W25Q' in k for k in symbols)
        item['fifo'] = check((folder/'probe.bin').read_bytes(),symbols,BASE,True)
        item['reconnect'] = test_cycle(folder,'nor')
        report['nor-'+profile]=item
        print('nor-'+profile,item['binSha256'],item['fifo'],flush=True)
    (fifo.WORK/'verified.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native',action='store_true')
    args = parser.parse_args()
    fifo.WORK.mkdir(exist_ok=True,parents=True)
    with sd.backend().project_lock(fifo.WORK):
        hal = fifo.prepare()
        probes(hal)
        if args.native:
            native(hal)
        assert fifo.sha(sd.HAL/fifo.SOURCE)==fifo.EXPECTED


if __name__=='__main__':
    main()
