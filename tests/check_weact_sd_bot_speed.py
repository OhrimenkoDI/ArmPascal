"""Build two H743 SRAM probes for a fixed BOT request. No hardware access."""
import json
from pathlib import Path
import re
import statistics
import struct
import check_weact_sd_usb_ram as sd
from check_weact_nor_ro import arm, BASE, OUTPUT, ROOT, sha
from unicorn import UC_HOOK_MEM_READ

WORK = ROOT/'build/weact-sd-bot-speed'
PROBE = sd.PROBE.with_name('sd_bot_speed_ram.pas')


def decode(raw, group):
    if not __debug__:
        raise RuntimeError('Assertions required')
    words = struct.unpack('<48I',raw)
    assert words[:2]==(0x424f5431,0) and words[10:12]==(5,32768), words[:12]
    assert not words[2]&0x30000 and words[3]==63999
    assert not (words[4]&0xf0f or words[5]&0x38 or words[6]&0x10000)
    assert words[7]==512*group and words[8]==0x4002 and 0<words[9]-words[7]<256
    cycles, ticks = words[12:22:2], words[13:22:2]
    assert all(c and t and abs(c-64000*t)<65000 for c,t in zip(cycles,ticks))
    median = statistics.median(cycles)
    return dict(cycles=cycles,ticks=ticks,median=median,KiBps=round(32*64000000/median,2),
                botBytes=words[9],registers=[hex(v) for v in words[2:7]])


def simulate(binary,symbols,group,fault):
    cpu = arm.Uc(arm.UC_ARCH_ARM, arm.UC_MODE_THUMB | arm.UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(arm.UC_CPU_ARM_CORTEX_M7)
    for addr,length in ((BASE,0x70000),(0xe000e000,4096),(0xe0001000,4096),
                        (0x58024000,4096),(0x52007000,4096)):
        cpu.mem_map(addr,length)
    cpu.mem_write(BASE,binary)
    cpu.reg_write(arm.UC_ARM_REG_XPSR,1<<24)

    def put(addr,value):
        cpu.mem_write(addr,struct.pack('<I',value & 0xffffffff))

    put(0x58024400,4)
    put(0xe000e014,63999)
    put(0x52007004,0x4002)
    ticks = 0
    sectors = 0
    buffers = set()

    def stub(machine, pc, width, name):
        nonlocal ticks,sectors
        a,b,c,d = (cpu.reg_read(reg) for reg in arm.REGS)
        result = 0
        if name=='SDSTART':
            assert b==48000000 and c==1
            cpu.mem_write(a,struct.pack('<II',1,1024))
            result = 1
        elif name=='HAL_GETTICK':
            result = ticks
        elif name=='SDWRITE':
            raise AssertionError('write reached SD')
        elif name in ('SDREAD','SDREADBLOCKS'):
            n = d+1 if name=='SDREADBLOCKS' else 1
            assert n==(1 if sectors<64 else group)
            assert b==sectors%64 and c%32==0
            assert BASE+len(binary)<=c<=symbols['__bss_end']-n*512
            buffers.add((c,n))
            data = b''.join(bytes([lba])*512 for lba in range(b,b+n))
            if sectors>=64 and b+n==64 and fault=='mismatch':
                data = data[:-1]+b'X'
            cpu.mem_write(c,data)
            result = int(not (fault=='error' and sectors==72))
            sectors += n
            if b==0:
                ticks += 10
        cpu.reg_write(arm.REGS[0],result)
        cpu.reg_write(arm.UC_ARM_REG_PC,cpu.reg_read(arm.UC_ARM_REG_LR))

    for name in ['SDSTART','HAL_INIT','HAL_GETTICK','SDREAD','SDWRITE']+(['SDREADBLOCKS'] if group>1 else []):
        addr, = [v for k,v in symbols.items() if k.split('_$$_')[-1].split('$')[0]==name]
        cpu.hook_add(arm.UC_HOOK_CODE,stub,name,begin=addr,end=addr)

    count = 0
    def read(machine, access, addr, size, value, data):
        nonlocal count
        if addr == 0x58024400:
            if struct.unpack('<I',cpu.mem_read(addr,4))[0] & 0x01000000:
                put(addr,0x03000004)
        else:
            count += 1
            if count > 1:
                put(addr,0xfff00000+ticks*64000+count)

    for addr in [0x58024400,0xe0001004]:
        cpu.hook_add(UC_HOOK_MEM_READ,read,begin=addr,end=addr)
    cpu.emu_start(BASE|1,symbols['ProbeDone'],count=30000000)
    assert cpu.reg_read(arm.UC_ARM_REG_PC)==symbols['ProbeDone']
    for addr,n in buffers:
        assert not any(cpu.mem_read(addr,n*512))
    raw = cpu.mem_read(OUTPUT,192)
    if fault=='ok':
        assert sectors==384 and decode(raw,group)['cycles']==(640001,)*5
    else:
        assert struct.unpack_from('<II',raw)==(0,11 if fault=='error' else 12)
    return dict(case=fault,sectors=sectors)


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    module = sd.backend()
    rtl = sd.ensure_compact_rtl(module,'ARMV7EM','VFPV3_D16',eabi=True)
    gnu = Path(module.tools({'root':ROOT})['armGnuBin'])
    WORK.mkdir(exist_ok=True,parents=True)
    report = {}
    with module.project_lock(WORK):
        for profile,opt in [('debug','-O-'),('release','-O2')]:
            for group in [1,8]:
                name = profile+str(group)
                out = WORK/name
                flags = ['-dSD_BOT_SINGLE'] if group==1 else []
                image,symbols = sd.compile_image(gnu,rtl,opt,out,PROBE,flags,[])
                code = (out/'probe.disasm.txt').read_text()
                assert not any('USB_INIT' in k for k in symbols)
                assert any('SDREADBLOCKS' in k for k in symbols)==(group==8)
                assert re.search(r'mov(?:s|\.w)\s+r1, #0\n[^\n]*\bbl\s+\w+ <WEACT_SD_STORAGE_\$\$_SDATTACH\$',code)
                tests = [simulate(image,symbols,group,f) for f in ('error','mismatch','ok')]
                record = dict(emulated=tests,binSha256=sha(out/'probe.bin'),bytes=len(image),
                              bssEnd=hex(symbols['__bss_end']),entry=hex(BASE),stop=hex(symbols['ProbeDone']),
                              output=hex(OUTPUT),outputBytes=192)
                report[name]=record
                print(name,record['binSha256'],len(image),flush=True)
        (WORK/'verified.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
