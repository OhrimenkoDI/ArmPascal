"""D193 + D195. Check long-lived integer values around calls to an ARM GCC function."""
import re
import struct

import check_abi_gcc_calls as gcc

IDS = [f'V{i:02}' for i in range(16)]
ROUNDS = 8
C_STEP = """
uint32_t CStep(uint32_t value) {
    return value * 3u + 11u;
}
"""


def pascal(nested=False):
    text = gcc.PASCAL.replace('array[0..7]', 'array[0..23]')
    lines = ["function CStep(V:LongWord):LongWord; cdecl; external name 'CStep';",
             "function PascalCaller(Dst:PWords; Tag:LongWord; A:SmallInt; B:Word):LongWord;",
             "  cdecl; public name 'PascalCaller';", 'var']
    if nested:
        for i,kind in enumerate(('Byte','Word','LongWord')):
            lines.append('  '+','.join(IDS[i::3])+':'+kind+';')
    else:
        lines.append('  '+','.join(IDS)+':Word;')
    lines.append('begin')
    for i,name in enumerate(IDS):
        lines.append(f'  {name}:=Tag+{19*i};')
    for j in range(ROUNDS):
        for i,name in enumerate(IDS):
            call = f'CStep(Tag+{i+j})'
            if nested:
                call = f'CStep({call})'
            lines.append(f'  {name}:={name}+{call}+{3*i+j};')
    for i,name in enumerate(IDS):
        lines.append(f'  Dst^[{i+8}]:={name};')
    lines.extend(['  Result:=Tag xor $FACE1357;', 'end;'])
    first = text.index('function PascalCaller', text.index('implementation'))
    last = text.index('function PascalSink', first)
    return text[:first]+'\n'.join(lines)+'\n'+text[last:]


def observe(out,target,nested=False):
    image = (out/'pair.bin').read_bytes()
    syms = {p[2]:int(p[0],16) for line in (out/'pair.symbols.txt').read_text().splitlines()
            if len(p:=line.split())==3}
    asm = (out/'pair.disasm.txt').read_text()
    sites = re.findall(r'\bbl(?:\.w)?\s+\w+ <CStep>',asm)
    count = len(IDS)*ROUNDS*(2 if nested else 1)
    assert len(sites)==count and len(image)<0x3f00
    cpu = gcc.Uc(gcc.UC_ARCH_ARM,gcc.UC_MODE_THUMB|gcc.UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(gcc.machine(target)['cpuModel'])
    flash,ram = target.flash_base,target.ram_base
    cpu.mem_map(flash,0x4000)
    cpu.mem_map(ram,0x2000)
    cpu.mem_write(flash,image)
    initial,stop,dst = ram+0x1ff8,flash+0x3ff0,ram+0x100
    a = gcc.arm
    saved = [getattr(a,'UC_ARM_REG_R'+str(i)) for i in range(4,12)]
    seeds = [0xCAFE4000+i for i in range(8)]
    visits, depths = [], set()

    def before(uc,pc,width,user):
        sp = uc.reg_read(a.UC_ARM_REG_SP)
        assert initial-2048<=sp<initial and sp%8==0
        depths.add(initial-sp)
        visits.append(uc.reg_read(a.UC_ARM_REG_R0))

    cpu.hook_add(gcc.UC_HOOK_CODE,before,begin=syms['CStep'],end=syms['CStep'])
    samples = gcc.samples()
    for tag,_,_ in samples:
        visits.clear()
        cpu.mem_write(ram,b'\xa5'*0x2000)
        cpu.reg_write(a.UC_ARM_REG_XPSR,1<<24)
        cpu.reg_write(a.UC_ARM_REG_SP,initial)
        cpu.reg_write(a.UC_ARM_REG_LR,stop|1)
        cpu.reg_write(a.UC_ARM_REG_R0,dst)
        cpu.reg_write(a.UC_ARM_REG_R1,tag)
        for reg,value in zip(saved,seeds):
            cpu.reg_write(reg,value)
        cpu.emu_start(syms['PascalCaller']|1,stop,count=20000)
        assert cpu.reg_read(a.UC_ARM_REG_PC)==stop and cpu.reg_read(a.UC_ARM_REG_SP)==initial
        assert cpu.reg_read(a.UC_ARM_REG_R0)==tag^0xFACE1357
        assert all(cpu.reg_read(r)==v for r,v in zip(saved,seeds))
        inputs = [(tag+i+j)&0xffffffff for j in range(ROUNDS) for i in range(len(IDS))]
        if nested:
            inputs = [x for v in inputs for x in (v,(3*v+11)&0xffffffff)]
        assert visits==inputs
        actual = struct.unpack('<16I',cpu.mem_read(dst+32,64))
        if nested:
            masks = (255,65535,0xffffffff)
            expected = tuple((tag + 19*i + ROUNDS*(9*tag+12*i+44) + 5*ROUNDS*(ROUNDS-1)) & masks[i%3]
                             for i in range(len(IDS)))
        else:
            expected = tuple((tag + 19*i + ROUNDS*(3*tag+6*i+11) + 2*ROUNDS*(ROUNDS-1)) & 65535
                             for i in range(len(IDS)))
        assert actual==expected,(target.name,tag,actual,expected)
        assert cpu.mem_read(dst,32)==b'\xa5'*32 and cpu.mem_read(dst+96,8)==b'\xa5'*8
    assert len(depths)==1
    return dict(binary=gcc.sha(out/'pair.bin'),assembly=gcc.sha(out/'pair.disasm.txt'),
                depthAtCStep=depths.pop(),imageBytes=len(image),sites=count,
                calls=count*len(samples),checks=len(IDS)*len(samples))
