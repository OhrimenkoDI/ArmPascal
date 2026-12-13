"""Build isolated 512-byte SDMMC benchmarks from a pinned, local storage unit.
No SWD access. The default image only reads the MBR and pre-partition gap.
"""
import argparse
import json
from pathlib import Path
import random
import re
import struct
import subprocess

import check_weact_sd_ram as sd

HERE = Path(__file__).parent.resolve()
SOURCE = HERE/'fixtures/mini_h743_pascal/sd_compare.pas'
PIN = '98da367c5742a8c7c598080d752732d34792bb68bbe2df9b108d5df7da59f643'
ORDER = list(range(128))
random.Random(743).shuffle(ORDER)


def emit(path, text):
    path.write_bytes(text.replace('\r\n','\n').replace('\n','\r\n').encode('ascii'))


def extract(path):
    if sd.sha(path) != PIN:
        raise ValueError('Unreviewed SD unit')
    src = path.read_text('cp1251')
    def part(a, b):
        start = src.index(a)
        return src[start:src.index(b, start)]

    text = ('type TSDCardSector = TSDSector;\nconst\n' +
            part('  SD_OK ', '  SD_ERR_NO_CARD ') +
            part('  SD_CMD0 ', '  // AXI SRAM') +
            '  SD_IDMA_BUF_ADDR = $24050000;\n' +
            part('  SD_R1_ERROR_MASK ', '  SD_CYCLES_5MS ') +
            ''.join(f'  SD_CYCLES_{ms}MS = {ms*64000};\n' for ms in (5,10,20,50,100,250,500)) +
            'var\n' + part('  SDCardLastError : byte;', '  SDCardMaintenanceActive') +
            part('  sdIDMABuf :', '  fatVolumeLBA ') +
            part('procedure SD_IDMAStop;', 'function SDCard_Init : byte;') +
            part('function SDCard_ReadSectorMode', 'function SDCard_WriteSectorMode') +
            part('procedure SDCard_RecordWriteElapsed', 'function FAT_ClusterLBA'))
    text = re.sub(r'//.*', '', text)
    text = re.sub(r'\s*if \(count and 0x03FF\) = 0 then ELRSTBSProxyService\(false\);', '', text)
    text = text.replace('ELRSTBSProxyService(false);','').replace('DC_bit','((Rd($E000ED14) shr 16) and 1)')
    text = re.sub('  sdDwtCycle : dword;.*', '', text).replace('sdDwtCycle','Rd(Counter)')
    text = text.replace('0x','$')
    offsets = dict(CMDR=12, IDMACTRLR=80, DCTRL=44, DLENR=40, ICR=56, STAR=52,
                   RESP1R=20, RESPCMDR=16, ARGR=8, DTIMER=36, IDMABASE0R=88)
    def addr(match):
        return f'\x24{0x52007000+offsets[match[1]]:08X}'
    text = re.sub(r'SDMMC1_(\w+)\s*:=\s*([^;]+);',lambda m:'Wr('+addr(m)+', '+m[2]+');',text)
    text = re.sub(r'SDMMC1_(\w+)',lambda m:'Rd('+addr(m)+')',text)
    assert 'SDMMC1_' not in text and 'ProxyService' not in text
    return text


def build(out, cid, legacy=None, blank=None, *, series=False, opt='-O2'):
    out.mkdir(exist_ok=True,parents=True)
    module = sd.backend()
    rtl = sd.ensure_compact_rtl(module,'ARMV7EM','VFPV3_D16',eabi=True)
    gnu = Path(module.tools({'root': sd.ROOT})['armGnuBin'])
    clock = sd.PROBE.read_text('ascii')
    emit(out/'clock.inc',clock[clock.index('function Rd('):clock.index('function Same(')])
    guard = ''.join(f'if Card.CID[{i}] <> \x24{v:08X} then Exit;\n' for i,v in enumerate(cid))
    emit(out/'identity.inc',guard+'if Card.Sectors <> 30535680 then Exit;\n')
    flags = []
    if series:
        assert not legacy and blank in (0,255)
        emit(out/'sector.inc',f'const Blank = {blank};\n')
        flags.extend(['-dCOMPARE','-dSD_BATCH_TEST'])
    elif legacy:
        assert blank in (0,255)
        order = ','.join(map(str,ORDER))
        emit(out/'sector.inc',f'const Blank = {blank}; Order: array[0..127] of Byte = ({order});\n'+extract(legacy))
        flags.append('-dCOMPARE')
    emit(out/'entry.s',""".syntax unified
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
2:  ldr r0, =0x24060000
    bl ProbeSD
.global ProbeDone
.thumb_func
ProbeDone:
    bkpt #0
    b ProbeDone
.ltorg
""")
    emit(out/'ram.ld',"""ENTRY(ProbeEntry)
MEMORY { SRAM (rwx) : ORIGIN = 0x24010000, LENGTH = 0x10000 }
SECTIONS {
 .text : { KEEP(*(.text.entry)) *(.text .text.* .rodata .rodata.*) . = ALIGN(4); } > SRAM
 .data : { *(.data .data.*) . = ALIGN(4); } > SRAM
 .bss : { . = ALIGN(4); __bss_start = .; *(.bss .bss.* COMMON) . = ALIGN(4); __bss_end = .; } > SRAM
}
""")
    def run(*cmd):
        p = subprocess.run(list(map(str,cmd)),cwd=out,capture_output=True,text=True)
        if p.returncode:
            raise RuntimeError(p.stdout+p.stderr)
        return p.stdout

    def tool(name):
        return gnu/('arm-none-eabi-'+name+'.exe')

    run(sd.FPC,'-n','-B','-Tembedded','-CpARMV7EM','-CfVFPV3_D16','-CaEABI',opt,
        '-CX','-FD'+str(gnu),'-XParm-none-eabi-','-Fu'+str(rtl),'-Fu'+str(sd.HAL),
        '-Fi'+str(out),'-FU'+str(out),*flags,SOURCE)
    run(tool('gcc'),*sd.FLAGS,'-nostdlib','-T','ram.ld','-Wl,--gc-sections','entry.s',
        'sd_compare.o','weact_sdmmc1.o',rtl/'system.o','-o','probe.elf')
    run(tool('objcopy'),'-O','binary','probe.elf','probe.bin')
    listing = run(tool('objdump'),'-d','probe.elf')
    (out/'probe.disasm.txt').write_bytes(listing.encode('ascii'))
    symbols = {k:int(v,16) for v,k in re.findall(r'^([0-9a-f]{8}) [TtBb] (\S+)$',run(tool('nm'),'-n','probe.elf'),re.M)}
    assert symbols['ProbeEntry']==sd.BASE and symbols['__bss_end']<=0x24020000
    binary = (out/'probe.bin').read_bytes()
    assert len(binary)%4==0 and len(binary)<=65536
    return binary,symbols

def model(image,symbols,cid,blank,fault,*,series=False):
    from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_HOOK_CODE
    cpu = sd.Uc(sd.UC_ARCH_ARM,sd.UC_MODE_THUMB|sd.UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(sd.UC_CPU_ARM_CORTEX_M7)
    for addr,length in [(sd.BASE,sd.LIMIT-sd.BASE),(0x58020000,0x5000),(sd.SD,4096),
                        (0xe0001000,4096),(0xe000e000,4096)]:
        cpu.mem_map(addr,length)
    cpu.mem_write(sd.BASE,image)
    cpu.reg_write(sd.UC_ARM_REG_XPSR,1<<24)
    def put(addr,value):
        cpu.mem_write(addr,struct.pack('<I',value))
    def word(addr):
        return int.from_bytes(cpu.mem_read(addr,4),'little')
    put(sd.RCC,5)
    def pll(*args):
        if word(sd.RCC)&0x1000000:
            put(sd.RCC,word(sd.RCC)|0x2000000)
    def tick(*args):
        put(0xe0001004,(word(0xe0001004)+1000)&0xffffffff)
    mbr = bytearray(512)
    mbr[510:] = b'\x55\xaa'
    mbr[450] = 12
    mbr[455] = 16 if fault=='partition' else 32
    initial = bytes([blank or 0])*512
    data = {n:initial for n in range(4096,4224)}
    if fault=='occupied':
        data[4160] = bytes([initial[0]^1])+initial[1:]
    before = data.copy()
    writes = []
    groups = []
    base = sd.SD
    # CPSMEN self-clears. For the legacy buffer, DATAEND follows the
    # clearing of the command flags, not the command response itself.
    def cmd_read(*args):
        put(base+12, word(base+12)&~4096)
    cpu.hook_add(UC_HOOK_MEM_READ,cmd_read,begin=base+12,end=base+15)
    pending = False
    def reg(machine,access,addr,width,value,user):
        nonlocal pending
        assert width==4
        if addr==base+56:
            put(base+52,word(base+52)&~value)
            if pending and value==0x0c0001c5:
                put(base+52,word(base+52)|256)
                pending = False
        if addr!=base+12:
            return
        if value&4096==0:
            return
        op = value&63
        arg = word(base+8)
        assert op in (0,8,55,41,2,3,9,7,13,6,17,24) or (series and op in (12,18,25))
        put(base+16,op)
        put(base+20,{8:426,41:0xc0ff8000,3:0x12340000,13:0x900}.get(op,0))
        status = {0:128,41:1}.get(op,64)
        if op==2:
            for i,v in enumerate(cid):
                put(base+20+4*i,v^int(fault=='identity'))
        if op==9:
            size=30535680//1024-1
            for i,v in enumerate((0x40000000,size>>16,(size&65535)<<16,0)):
                put(base+20+4*i,v)
        if op in (18,25):
            ptr=word(base+88)
            length=word(base+40)
            assert word(base+80)==1 and value&64 and length in (4096,16384,65536)
            assert word(base+44)==(0x92 if op==18 else 0x90)
            assert ptr==(0x24030000 if op==25 else 0x24040000)+(arg-4096)*512
            assert 4096<=arg and arg+length//512<=4224
            groups.append((op,length//512))
            for i in range(length//512):
                if op==18:
                    cpu.mem_write(ptr+i*512,data[arg+i])
                else:
                    writes.append(arg+i)
                    data[arg+i]=bytes(cpu.mem_read(ptr+i*512,512))
            status |= 256
            if fault=='stop' and op==25 and len(writes)==136:
                status |= 2
        if op==12 and fault=='stop' and len(writes)==136:
            status=4
        if op in (17,24):
            ptr=word(base+88)
            assert word(base+80)==1 and word(base+40)==512 and value&64
            assert word(base+44)==(0x92 if op==17 else 0x90)
            assert ptr%32==0 and 0x24020000<=ptr<=0x24060200
            if op==17:
                cpu.mem_write(ptr,bytes(mbr) if not arg else data[arg])
                if fault=='verify' and len(writes)==128 and arg==4096:
                    cpu.mem_write(ptr,bytes([data[arg][0]^1]))
            else:
                assert blank is not None and 4096<=arg<4224
                writes.append(arg)
                data[arg]=bytes(cpu.mem_read(ptr,512))
            pending = ptr==0x24050000
            if not pending:
                status |= 256
        put(base+52,status)
    cpu.hook_add(UC_HOOK_MEM_READ,pll,begin=sd.RCC,end=sd.RCC+3)
    cpu.hook_add(UC_HOOK_MEM_READ,tick,begin=0xe0001004,end=0xe0001007)
    cpu.hook_add(UC_HOOK_MEM_WRITE,reg,begin=base,end=base+96)
    delay,=[v for k,v in symbols.items() if '_$$_DELAY$' in k]
    cpu.hook_add(UC_HOOK_CODE,lambda m,a,n,u:m.reg_write(sd.UC_ARM_REG_PC,m.reg_read(sd.UC_ARM_REG_LR)),begin=delay,end=delay)
    cpu.emu_start(sd.BASE|1,symbols['ProbeDone'],count=230000000)
    head=struct.unpack('<4I',cpu.mem_read(sd.OUTPUT,16))
    assert cpu.reg_read(sd.UC_ARM_REG_PC)==symbols['ProbeDone'] and data==before,(head,len(writes))
    if fault:
        assert head[0]==0 and head[1]==dict(identity=3,partition=4,occupied=6,verify=10,stop=11)[fault],head
        assert len(writes)=={'verify':256,'stop':264}.get(fault,0)
    elif blank is None:
        assert not writes and head==(0x53444331,0,0,0),head
    else:
        assert head==(0x53444331,0,16,1),head
        seq=list(range(4096,4224))
        if series:
            assert writes==seq*17
            order = (1,8,32,128,128,32,8,1,32,1,128,8,8,128,1,32)
            assert groups==[(op,k) for k in order if k>1 for op in (25,18) for _ in range(128//k)]
        else:
            assert writes==(seq*4+[4096+i for i in ORDER]*4)*2+seq
    return len(writes)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture',type=Path,help='verified read capture from check_weact_sd_ram')
    parser.add_argument('--unit',type=Path,help='pinned copy of storage unit in build')
    parser.add_argument('--backup',type=Path,help='64 KiB blank gap read from the same card')
    args=parser.parse_args()
    if not __debug__ or bool(args.unit)!=bool(args.backup):
        parser.error('Assertions required. Provide both --unit and --backup for write benchmark.')
    raw=args.capture.read_bytes()
    assert len(raw)==1664 and raw[128:640]==raw[1152:] and struct.unpack_from('<II',raw)==(0x53443034,0)
    assert struct.unpack_from('<I',raw,20)[0]==30535680 and any(raw[40:56])
    cid=struct.unpack_from('<4I',raw,40)
    blank=None
    faults=['identity','partition','']
    if args.unit:
        assert args.unit.resolve().is_relative_to((sd.ROOT/'build').resolve())
        data=args.backup.read_bytes()
        assert len(data)==65536 and data in (bytes(65536),b'\xff'*65536)
        blank=data[0]
        faults=['identity','partition','occupied','verify','']
    out=sd.ROOT/'build/weact-sd-compare-20261213'/('compare' if args.unit else 'snapshot')
    image,symbols=build(out,cid,args.unit,blank)
    cases={f or 'normal':model(image,symbols,cid,blank,f) for f in faults}
    info=dict(sha256=sd.sha(out/'probe.bin'),bytes=len(image),stop=hex(symbols['ProbeDone']),
              writesInModel=cases,unitSha256=PIN if args.unit else None,
              driverSha256=sd.sha(sd.HAL/'weact_sdmmc1.pas'),compilerSha256=sd.sha(sd.FPC))
    print(info)
    (out/'verified.json').write_text(json.dumps(info,indent=2))


if __name__=='__main__':
    main()
