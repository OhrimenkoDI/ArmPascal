"""Replay the handwritten GOZ-Window Move from the native STM32F767 image."""
import argparse
import hashlib
import json
from pathlib import Path

from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
                     UC_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB)
from unicorn.arm_const import (UC_CPU_ARM_CORTEX_M7, UC_ARM_REG_LR, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R5, UC_ARM_REG_SP,
                               UC_ARM_REG_XPSR)

from emulator_version import engine_info


ROOT = Path(__file__).resolve().parents[1]
IMAGE_SHA256 = '8c86c51621dd6968481dc88dccd0e72e3882e563095d056e3862dded187e7570'
FLASH_BASE = 0x08000000
RETURN = 0x0800FFF0
RAM_BASE = 0x20000000
MOVE = 0x08004CC4
MOVE_END = 0x08004D08
INPUT = bytes(range(0x10,0x60))


def observe(image, size, delta, *, entry=MOVE, end=MOVE_END, budget=None):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(FLASH_BASE, 0x10000)
    cpu.mem_write(FLASH_BASE, image)
    cpu.mem_map(RAM_BASE, 0x1000)
    cpu.mem_write(RAM_BASE, b'\xa5'*0x1000)
    src = RAM_BASE+0x101
    dst = src+delta
    cpu.mem_write(src, INPUT)
    for register,value in ((UC_ARM_REG_R0,src),(UC_ARM_REG_R1,dst),(UC_ARM_REG_R2,size),
                           (UC_ARM_REG_LR,RETURN|1),(UC_ARM_REG_SP,RAM_BASE+0xFF0),(UC_ARM_REG_XPSR,1<<24)):
        cpu.reg_write(register,value)
    accesses = {}
    returned = []

    def code(current,address,_size,_user):
        if address==RETURN:
            returned.append(True)
            current.emu_stop()
        else:
            assert entry<=address<end,hex(address)

    def memory(_cpu,access,address,width,_value,_user):
        if not RAM_BASE<=address<RAM_BASE+0x800:
            return
        key=('write' if access==UC_MEM_WRITE else 'read')+str(width)
        accesses[key]=accesses.get(key,0)+1

    cpu.hook_add(UC_HOOK_CODE,code)
    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,memory)
    if budget is None:
        budget=64 if size==0 else 300
    cpu.emu_start(entry|1,0,count=budget)
    return {'size':size,'destinationDelta':delta,'returned':bool(returned),
            'instructionBudget':budget,'remainingTail':f'0x{cpu.reg_read(UC_ARM_REG_R5):08X}',
            'accesses':accesses,'destinationHex':cpu.mem_read(dst,max(size,1)).hex()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bin',type=Path,help='The original GOZWindow.bin')
    args = parser.parse_args()
    image = args.bin.read_bytes()
    digest = hashlib.sha256(image).hexdigest()
    if digest!=IMAGE_SHA256:
        raise ValueError(f'Native GOZWindow.bin SHA-256 differs: {digest}')
    rows = {}
    for name,size,delta,counts,expected in (
        ('zero',0,0x202,{'read1':15,'write1':15},'10'),
        ('short',15,0x202,{'read1':15,'write1':15},INPUT[:15].hex()),
        ('oneBlock',16,0x202,{'read4':4,'write4':4},INPUT[:16].hex()),
        ('blockAndTail',17,0x202,{'read4':4,'write4':4,'read1':1,'write1':1},INPUT[:17].hex()),
        ('nbns32',32,0x202,{'read4':8,'write4':8},INPUT[:32].hex()),
        ('overlapForwardShort',8,1,{'read1':8,'write1':8},'10'*8),
        ('overlapForwardBlock',20,1,{'read4':4,'write4':4,'read1':4,'write1':4},
         '101112131315161717191a1b1b1d1e1f1f1f1f1f'),
        ('overlapBackwardBlock',20,-1,{'read4':4,'write4':4,'read1':4,'write1':4},INPUT[:20].hex()),
    ):
        row=observe(image,size,delta)
        assert row['returned']==bool(size),row
        assert row['accesses']==counts and row['destinationHex']==expected,row
        assert row['remainingTail']==('0x00000000' if size else '0xFFFFFFF1'),row
        rows[name]=row
    output={'target':'STM32F767ZI','hardwareTested':False,'emulator':engine_info(),
            'imageSha256':digest,'imageBytes':len(image),'entry':f'0x{MOVE:08X}',
            'scenarios':rows}
    path=ROOT/'reports/goz-window-move-audit-tests.json'
    path.write_text(json.dumps(output,indent=2)+'\n',encoding='utf-8')
    print(len(rows),'native Move observations passed')


if __name__=='__main__':
    main()
