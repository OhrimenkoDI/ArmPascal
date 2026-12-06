"""Independent instruction sequence exposing Unicorn #2309 before runtime tests."""
import sys
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tmp/testdeps'))
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_MEM_READ
from unicorn.arm_const import (UC_CPU_ARM_CORTEX_M4, UC_CPU_ARM_CORTEX_M7,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_XPSR, UC_ARM_REG_PC)
from emulator_version import engine_info


class EmulatorTests(unittest.TestCase):
    def test_pinned_engine_and_conditional_load_with_memory_hook(self):
        engine_info()
        # movs r0,0; cmp r0,0; itt eq; ldreq r1,[r2]; beq target;
        # nop; target: cmp r0,0; bne end; nop. No compiler involved.
        code=bytes.fromhex('0020002804bf116800e000bf002800d100bf')
        for model in [UC_CPU_ARM_CORTEX_M4,UC_CPU_ARM_CORTEX_M7]:
            for hooked in [False,True]:
                with self.subTest(model=model,hooked=hooked):
                    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
                    cpu.ctl_set_cpu_model(model)
                    cpu.mem_map(0x1000,0x1000);cpu.mem_map(0x20000000,0x1000)
                    cpu.mem_write(0x1000,code);cpu.mem_write(0x20000000,b'\x78\x56\x34\x12')
                    cpu.reg_write(UC_ARM_REG_R2,0x20000000);cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
                    reads=[]
                    if hooked:cpu.hook_add(UC_HOOK_MEM_READ,lambda uc,a,p,n,v,u:reads.append((p,n)))
                    cpu.emu_start(0x1001,0x1012,count=30)
                    self.assertEqual(cpu.reg_read(UC_ARM_REG_PC),0x1012)
                    self.assertEqual(cpu.reg_read(UC_ARM_REG_R1),0x12345678)
                    self.assertEqual(reads,[(0x20000000,4)] if hooked else [])


if __name__=='__main__':unittest.main()
