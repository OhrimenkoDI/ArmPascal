"""Exercise the actual multi-sector ARM routines with modelled SDMMC1 registers."""
import struct
import check_weact_msc_storage as arm
from check_weact_sd_ram import BASE, LIMIT, SD
from unicorn import UC_HOOK_MEM_WRITE


def check_batch(binary, symbols, *, writing=False):
    key = '_$$_SDWRITEBLOCKS$' if writing else '_$$_SDREADBLOCKS$'
    single, multi = (24,25) if writing else (17,18)
    entry, = [v for k,v in symbols.items() if key in k]
    stop = symbols['ProbeDone']
    card = BASE+0x20000
    sectors = 30535680
    rejected = ('empty','oversize','past_end','overrun','wrap','misaligned','outside','cache')
    if writing:
        rejected += ('permanent','temporary')
    valid = ('single','pair','last','ok')
    aborts = ('stop','busy','ready')
    faults = ('cmd_timeout','crc','data_timeout','idma','short','unready')
    if writing:
        faults += ('underrun',)
    for case in valid+rejected+aborts+faults:
        cpu = arm.Uc(arm.UC_ARCH_ARM, arm.UC_MODE_THUMB | arm.UC_MODE_MCLASS)
        cpu.ctl_set_cpu_model(arm.UC_CPU_ARM_CORTEX_M7)
        for addr,length in ((BASE,LIMIT-BASE),(SD,4096),(0xe000e000,4096)):
            cpu.mem_map(addr,length)
        cpu.mem_write(BASE,binary)
        def put(a,v):
            cpu.mem_write(a,struct.pack('<I',v))
        def get(a):
            return int.from_bytes(cpu.mem_read(a,4),'little')

        count = {'single':1,'pair':2,'empty':0,'oversize':1025}.get(case,64)
        start = {'past_end':sectors,'overrun':sectors-count+1,'last':sectors-count,
                 'wrap':0xfffffff0}.get(case,7)
        target = {'misaligned':card+260,'outside':LIMIT-count*512+32,
                  'last':LIMIT-65536}.get(case,card+256)
        put(card,0x12340000)
        put(card+4,sectors)
        put(card+52,{'permanent':0x2000,'temporary':0x1000}.get(case,0))
        put(0xe000ed14,0x10000 if case=='cache' else 0)
        sequence = []

        def write(machine,access,addr,width,value,data):
            assert width==4
            if addr==SD+0x38:
                put(SD+0x34,0)
            if addr!=SD+12:
                return
            op = value & 63
            sequence.append(op)
            assert op in (13,single,multi,12)
            arg = get(SD+8)
            status = 64
            put(SD+16,op)
            put(SD+20,0x900)
            if op==13:
                assert value==0x110d and arg==0x12340000
                if case=='unready' or (case=='ready' and len(sequence)>1):
                    status = 4
            elif op==12:
                assert value==0x118c and arg==0
                assert not any(get(SD+k) for k in (0x28,0x2c,0x50))
                if case=='stop':
                    status = 1
                if case=='busy':
                    status |= 0x100000
            else:
                assert value==0x1140+op and arg==start
                assert get(SD+0x28)==count*512 and get(SD+0x2c)==(0x90 if writing else 0x92)
                assert get(SD+0x50)==1 and get(SD+0x58)==target
                status = {'cmd_timeout':4,'crc':0x142,'data_timeout':0x48,
                          'underrun':0x150,'idma':0x08000140}.get(case,0x140)
                put(SD+0x30,4 if case=='short' else 0)
            put(SD+0x34,status)

        cpu.hook_add(UC_HOOK_MEM_WRITE,write,begin=SD,end=SD+0x60)
        for reg,v in zip(arm.REGS,(card,start,target,count-1)):
            cpu.reg_write(reg,v & 0xffffffff)
        cpu.reg_write(arm.UC_ARM_REG_SP,LIMIT)
        cpu.reg_write(arm.UC_ARM_REG_XPSR,1<<24)
        cpu.reg_write(arm.UC_ARM_REG_LR,stop|1)
        cpu.emu_start(entry|1,stop,count=110000000 if writing else 10000000)
        assert cpu.reg_read(arm.UC_ARM_REG_PC)==stop,case
        assert cpu.reg_read(arm.UC_ARM_REG_SP)==LIMIT
        expected = [13,multi,12,13]
        if case in rejected:
            expected = []
        elif case=='single':
            expected = [13,single,13]
        elif case=='unready':
            expected = [13]
        elif case in ('stop','busy'):
            expected = [13,multi,12]
        assert sequence==expected,(case,sequence[:8])
        assert cpu.reg_read(arm.REGS[0])==int(case in valid),case
        assert get(card+4)==(0 if case in aborts else sectors),case
        assert get(SD+0x50)==get(SD+0x2c)==0
        if case in faults and case!='unready':
            assert get(card+12)==multi
    return valid+rejected+aborts+faults
