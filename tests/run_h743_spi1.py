"""Verify the H743 SPI1 initializer and byte-sized FIFO transfers on ARM."""

import json
import struct
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7

import apc
from compat.h743_spi1 import LIBRARY
from compat.targets import get_target
from run_f767_goz_uart import read_symbols


WORK = apc.ROOT / 'build/h743-spi1'
NAME = 'H743Spi1Probe'
TARGET = get_target('STM32H743VI')
MARKER = 0x600D00CF
RCC, GPIOB, GPIOD, SPI1 = 0x58024400,0x58020400,0x58020C00,0x40013000
SOURCE = f"""program {NAME};
const Route:Module_Struct=(($513,$514,$537,$FFFFFFFF),
                            (__SPI_CONFIG,__SPI_CONFIG,__SPI_CONFIG,$FFFFFFFF));
var FifoTx:Byte; absolute $40013020; volatile; sfr;
    FifoRx:Byte; absolute $40013030; volatile; sfr;
    Results:array[0..1] of DWord;
begin
  GPIOBEN_bit:=1;
  GPIODEN_bit:=1;
  SPI1EN_RCC_APB2ENR_bit:=1;
  SPI1RST_bit:=1;
  SPI1RST_bit:=0;
  SPI1_Init_Advanced(_SPI_FPCLK_DIV32,_SPI_MASTER or _SPI_8_BIT or _SPI_CLK_IDLE_LOW or
    _SPI_FIRST_CLK_EDGE_TRANSITION or _SPI_MSB_FIRST or _SPI_SS_DISABLE or
    _SPI_SSM_ENABLE or _SPI_SSI_1,@Route);
  SPE_bit:=0;
  SPI1_IFCR:=$1FF8;
  SPI1_CR2:=1;
  SSI_bit:=1;
  SPE_bit:=1;
  CSTART_bit:=1;
  FifoTx:=$9F;
  Results[0]:=FifoRx;
  Results[1]:={MARKER};
  while true do;
end.
"""


def verify(out):
    symbols = read_symbols(out / (NAME + '.symbols.txt'))
    result, = (value for name,value in symbols.items() if name.endswith('_$$_RESULTS'))
    cpu = Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for address,size in ((TARGET.flash_base,TARGET.flash_bytes),(TARGET.ram_base,TARGET.ram_bytes),
                         (0x58020000,0x5000),(SPI1,0x1000),(0xE000E000,0x2000)):
        cpu.mem_map(address,size)
    cpu.mem_write(SPI1+0x30,b'\xef')
    blob = (out / (NAME + '.bin')).read_bytes()
    cpu.mem_write(TARGET.flash_base,blob)
    stack, reset = struct.unpack_from('<II',blob)
    cpu.reg_write(UC_ARM_REG_SP,stack)
    cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    done, reads, writes = [],[],[]

    def observe(machine,operation,address,width,value,_):
        if SPI1<=address<SPI1+0x40:
            if operation==UC_MEM_READ:
                reads.append((address-SPI1,width))
            else:
                writes.append((address-SPI1,width,value))
        if address==result+4 and value==MARKER:
            done.append(value)
            machine.emu_stop()

    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,observe)
    cpu.emu_start(reset,0,count=400000)
    assert done==[MARKER]

    def word(address):
        return struct.unpack('<I',cpu.mem_read(address,4))[0]

    assert word(result)==0xEF
    assert word(RCC+0xE0)==0x0A
    assert word(RCC+0xF0)==0x1000
    assert word(RCC+0x98)==0
    assert word(GPIOB+0x20)==0x55000 and word(GPIOD+0x20)==0x50000000
    assert word(GPIOB)==0x280 and word(GPIOD)==0x8000
    assert reads==[(0,4)]*5+[(0x30,1)],reads
    expected=[(4,4,0),(8,4,0x40000007),(12,4,0x04400000),(16,4,0),(0,4,0x1000),
              (0,4,0x1000),(24,4,0x1FF8),(4,4,1),(0,4,0x1000),(0,4,0x1001),
              (0,4,0x1201),(0x20,1,0x9F)]
    assert writes==expected,writes
    return {'reads':reads,'writes':writes}


def main():
    WORK.mkdir(parents=True,exist_ok=True)
    source = WORK / (NAME + '.mpas')
    source.write_bytes(SOURCE.replace('\n','\r\n').encode('ascii'))
    results = {}
    for profile in ('debug','release'):
        out = WORK / profile
        built = apc.build(source,[],out,profile,target=TARGET.name,libraries=(LIBRARY,'uart-init-h743'))
        results[profile] = {'sha256':built['sha256'],**verify(out)}
        print(profile,'SPI1 GPIOS, mode, start and byte FIFO accesses verified')
    (WORK / 'results.json').write_text(json.dumps(results,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
