"""Build, emulate or decode fixed-length H743 storage reads. No SWD access."""
import json
from pathlib import Path
import re
import statistics
import struct
import sys
import check_weact_nor_ro as build
from check_weact_nor_ro import arm, BASE, OUTPUT, ROOT, sha
from unicorn import UC_HOOK_MEM_READ
from weact_sd_batch_model import check_batch

WORK = ROOT/'build/weact-storage-speed'
PROBE = ROOT/'tests/fixtures/mini_h743_pascal/storage_speed_ram.pas'
CLOCK = 64000000
SIZE = 32768
MEDIA = ('SDMMC1','SPI1','QUADSPI')


def decode(raw, *, legacy=False):
    if not __debug__:
        raise RuntimeError('Assertions required')
    words = struct.unpack('<48I',raw)
    assert words[:2] == (0x53424431 if legacy else 0x53424432,0) and words[11] == SIZE, words[:12]
    assert not words[2]&0x30000 and words[3] == CLOCK//1000-1
    assert not (words[4]&0xf0f or words[5]&0x38 or words[6]&0x10030 or words[7]&0x7000)
    assert words[8] == 0x4002 and (words[9] >> 28) & 7 == 1 and words[10] >> 24 == 1
    results = {}
    for i,medium in enumerate(MEDIA):
        start = 12+i*10
        cycles = words[start:start+10:2]
        times = words[start+1:start+10:2]
        assert all(c and t and abs(c-t*(CLOCK//1000)) <= CLOCK//1000+1000 for c,t in zip(cycles,times))
        median = statistics.median(cycles)
        results[medium] = dict(cycles=cycles, ticksMs=times, medianCycles=median,
                               cyclesPerByte=round(median/SIZE,3),
                               KiBps=round(SIZE*CLOCK/median/1024,2))
    return dict(registers=[hex(v) for v in words[2:11]],results=results)


def check_code(path):
    code = path.read_text()
    part = code.split('<STORAGE_SPEED_RAM_$$_MEASURE$PLONGWORD>:',1)[1].split('\n\n',1)[0]
    calls = re.findall(r'^([0-9a-f]{8}):.*\bbl\s+\w+ <\w+_\$\$_(\w+)',part,re.M)
    assert [op for _,op in calls] == ['READRANGE','HAL_GETTICK','SYNC','RD',
                                       'READRANGE','SYNC','RD','HAL_GETTICK'],calls
    assert 'e0001004' in part.lower()
    transfer = r'\bbl\s+\w+ <WEACT_SDMMC1_\$\$_TRANSFER\$'
    assert len(re.findall(transfer,code))==2
    assert len(re.findall(r'mov(?:s|\.w)\s+r3, #0\n[^\n]*'+transfer,code))==2
    return dict(start=calls[3][0],read=calls[4][0],end=calls[6][0])


def summary(captures):
    """Pool independent repetitions by profile, using median cycles before rounding."""
    result = {}
    for medium in MEDIA:
        rows = {}
        for profile in ('debug','release'):
            values = [v for c in captures if c['profile']==profile
                      for v in c['results'][medium]['cycles']]
            median = statistics.median(values)
            rows[profile] = dict(n=len(values),medianCycles=median,
                                 minCycles=min(values),maxCycles=max(values),
                                 cyclesPerByte=round(median/SIZE,3),
                                 KiBps=round(CLOCK*SIZE/1024/median,2))
        rows['gainPercent'] = round((rows['debug']['medianCycles']/rows['release']['medianCycles']-1)*100,2)
        result[medium] = rows
    return result


def simulate(binary, symbols, fault):
    cpu = arm.Uc(arm.UC_ARCH_ARM, arm.UC_MODE_THUMB | arm.UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(arm.UC_CPU_ARM_CORTEX_M7)
    for addr,length in ((BASE,0x70000),(0xe000e000,4096),(0xe0001000,4096),
                        (0x58024000,4096),(0x52007000,4096),(0x40013000,4096),(0x52005000,4096)):
        cpu.mem_map(addr,length)
    cpu.mem_write(BASE,binary)
    cpu.reg_write(arm.UC_ARM_REG_XPSR,1<<24)
    def put(addr,value):
        cpu.mem_write(addr,struct.pack('<I',value & 0xffffffff))

    put(0x58024400,4)
    put(0xe000e014,63999)
    put(0x52007004,0x4002)
    put(0x40013008,0x10000007)
    put(0x52005000,0x01000001)
    put(0xe000edfc,0x100)
    put(0xe0001000,0x40000000)
    put(0xe0001004,0x1234)
    put(0xe000ed14,0x10000 if fault=='cache' else 0)
    ticks = 0
    calls = [0,0,0]
    batches = 0
    dests = set()

    def stub(machine, pc, width, name):
        nonlocal ticks, batches
        a,b,c = (cpu.reg_read(reg) for reg in arm.REGS[:3])
        result = 0
        if name == 'SDSTART':
            assert b==48000000 and c==1
            result = 1
        elif name == 'HAL_GETTICK':
            result = ticks & 0xffffffff
        elif name == 'SDREADBLOCKS':
            assert b==0 and calls[0]==SIZE//512 and cpu.reg_read(arm.REGS[3])==SIZE//512-1
            assert c%32==0 and BASE+len(binary) <= c <= symbols['__bss_end']-SIZE
            assert c-min(dests)==SIZE
            dests.add(c)
            batches += 1
            ticks += 10
            if fault!='sdio':
                block = b''.join(bytes([n])*512 for n in range(SIZE//512))
                cpu.mem_write(c,block[:-1] if fault=='short' else block)
                result = 1
        elif name in ('SDREAD','NORREAD'):
            dev = 0 if name=='SDREAD' else a+1
            length = 512 if dev==0 else 4096
            assert b == calls[dev] % (SIZE//length) and c%32==0
            assert BASE+len(binary) <= c <= symbols['__bss_end']-length
            dests.add(c-b*length)
            calls[dev] += 1
            if fault=='io' and dev==1 and calls[dev]==9:
                result = 1
            else:
                data = bytearray([b+dev])*length
                if dev==2 and calls[dev]==16 and fault=='mismatch':
                    data[-1] ^= 1
                cpu.mem_write(c,bytes(data))
                result = int(dev==0)
            if b==0:
                ticks += 10
        cpu.reg_write(arm.REGS[0],result)
        cpu.reg_write(arm.UC_ARM_REG_PC,cpu.reg_read(arm.UC_ARM_REG_LR))

    for name in ('SDSTART','HAL_INIT','NOROPEN','HAL_GETTICK','SDREAD','SDREADBLOCKS','NORREAD'):
        addr, = [v for k,v in symbols.items() if k.split('_$$_')[-1].split('$')[0]==name]
        cpu.hook_add(arm.UC_HOOK_CODE,stub,name,begin=addr,end=addr)

    count = 0
    def read(machine, access, addr, size, value, data):
        nonlocal count
        if addr == 0x58024400:
            if struct.unpack('<I',cpu.mem_read(addr,4))[0] & 0x01000000:
                put(addr,0x03000004)
        elif fault!='stopped':
            count += 1
            if count > 1:
                put(addr,0xfff00000+ticks*64000+count)
    for addr in [0x58024400,0xe0001004]:
        cpu.hook_add(UC_HOOK_MEM_READ,read,begin=addr,end=addr)
    cpu.emu_start(BASE|1,symbols['ProbeDone'],count=60000000)
    assert cpu.reg_read(arm.UC_ARM_REG_PC)==symbols['ProbeDone']
    assert cpu.mem_read(0xe0001000,8)==struct.pack('<II',0x40000000,0x1234)
    assert cpu.mem_read(0xe000edfc,4)==struct.pack('<I',0x100)
    for address in dests:
        assert not any(cpu.mem_read(address,SIZE))
    raw = cpu.mem_read(OUTPUT,192)
    magic,status = struct.unpack_from('<II',raw)
    if fault=='ok':
        assert calls == [64,48,48] and batches==5 and len(dests)==2
        for row in decode(raw)['results'].values():
            assert row['cycles']==(640001,)*5
    else:
        expected = {'cache':1,'stopped':6,'io':21,'mismatch':33,'sdio':11,'short':13}
        assert magic==0 and status==expected[fault], (fault,status,calls)
    return dict(case=fault,status=status,calls=calls,batches=batches)


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    if len(sys.argv)>1:
        for path in sys.argv[1:]:
            raw = Path(path).read_bytes()
            print(path,json.dumps(decode(raw,legacy=raw[:4]==b'1DBS')))
        return
    module = build.backend()
    rtl = build.ensure_compact_rtl(module,'ARMV7EM','VFPV3_D16',eabi=True)
    gnu = Path(module.tools({'root':ROOT})['armGnuBin'])
    WORK.mkdir(exist_ok=True,parents=True)
    report = {}
    with module.project_lock(WORK):
        for profile,opt in [('debug','-O-'),('release','-O2')]:
            out,image,symbols = build.compile_probe(gnu,rtl,opt,WORK,PROBE,'ProbeSpeed',['weact_sdmmc1'])
            assert not any('SDWRITE' in k or 'USB_INIT' in k for k in symbols)
            tests = [simulate(image,symbols,f) for f in ('cache','stopped','io','mismatch','sdio','short','ok')]
            record = dict(interval=check_code(out/'probe.disasm.txt'),
                          emulated=tests,sdBatch=check_batch(image,symbols),binSha256=sha(out/'probe.bin'),bytes=len(image),
                          bssEnd=hex(symbols['__bss_end']),entry=hex(BASE),stop=hex(symbols['ProbeDone']),
                          output=hex(OUTPUT),outputBytes=192)
            print(profile,record,flush=True)
            report[profile]=record
        (WORK/'verified.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
