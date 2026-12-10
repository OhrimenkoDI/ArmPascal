"""Check both H743 APB groups and six UART pin routes on emitted ARM."""

import json
import struct
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_UNMAPPED, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7

import apc
from compat.h743_uart_init import LIBRARY
from compat.targets import get_target
from run_f767_goz_uart import read_symbols


WORK = apc.ROOT / 'build/h743-uart-init'
NAME = 'H743UartInitProbe'
TARGET = get_target('STM32H743VI')
MARKER = 0x600D00CD
RCC = 0x58024400
GPIO = 0x58020000
ROUTES = ((1,0x40011000,0,9,10,7,115200,16_000_000),
          (2,0x40004400,0,2,3,7,115200,32_000_000),
          (3,0x40004800,3,8,9,7,115200,32_000_000),
          (4,0x40004C00,0,0,1,8,420000,32_000_000),
          (6,0x40011400,2,6,7,7,921600,16_000_000),
          (7,0x40007800,4,8,7,7,420000,32_000_000))
SOURCE = f"""program {NAME};
const Uart6Pins:Module_Struct=(($726,$727,0xFFFFFFFF));
var Results: array[0..1] of DWord;
begin
  UART1_Init_Advanced(115200,_UART_8_BIT_DATA,_UART_NOPARITY,_UART_ONE_STOPBIT,@_GPIO_MODULE_UART1_PA9_10);
  UART2_Init_Advanced(115200,_UART_8_BIT_DATA,_UART_NOPARITY,_UART_ONE_STOPBIT,@_GPIO_MODULE_UART2_PA23);
  UART3_Init_Advanced(115200,_UART_8_BIT_DATA,_UART_NOPARITY,_UART_ONE_STOPBIT,@_GPIO_MODULE_UART3_PD89);
  UART4_Init_Advanced(420000,_UART_8_BIT_DATA,_UART_NOPARITY,_UART_ONE_STOPBIT,@_GPIO_MODULE_UART4_PA01);
  UART6_Init_Advanced(921600,_UART_8_BIT_DATA,_UART_NOPARITY,_UART_ONE_STOPBIT,@Uart6Pins);
  UART7_Init_Advanced(420000,_UART_8_BIT_DATA,_UART_NOPARITY,_UART_ONE_STOPBIT,@_GPIO_MODULE_UART7_PE87);
  USART1_CR1.UE := 0;
  USART1_CR2 := $80;
  USART1_CR2.CLKEN := 1;
  if (USART1_CR2.CLKEN = 1) then USART1_CR2.CLKEN := 0;
  USART1_CR1.UE := 1;
  Results[0] := 6;
  Results[1] := {MARKER};
  while true do;
end.
"""


def verify(out):
    symbols = read_symbols(out / (NAME + '.symbols.txt'))
    result, = (value for name,value in symbols.items() if name.endswith('_$$_RESULTS'))
    cpu = Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for address,size in ((TARGET.flash_base,TARGET.flash_bytes),(TARGET.ram_base,TARGET.ram_bytes),
                         (GPIO,0x5000),(0x40004000,0x1000),(0x40007000,0x1000),(0x40011000,0x1000),
                         (0xE000E000,0x2000)):
        cpu.mem_map(address,size)

    def put(address,value):
        cpu.mem_write(address,struct.pack('<I',value))

    def read(address):
        return struct.unpack('<I',cpu.mem_read(address,4))[0]

    put(RCC+0x1C,0x540)
    put(RCC+0xE0,2)
    put(RCC+0xE8,1)
    put(RCC+0xF0,2)
    for port in (0,2,3,4):
        for offset in (0,4,8,12,32,36):
            put(GPIO+0x400*port+offset,0x55555555)

    blob = (out / (NAME + '.bin')).read_bytes()
    cpu.mem_write(TARGET.flash_base,blob)
    stack, reset = struct.unpack_from('<II',blob)
    cpu.reg_write(UC_ARM_REG_SP,stack)
    cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    done = []
    writes = {base:[] for _,base,*_ in ROUTES}

    def observe(machine,_operation,address,width,value,_):
        base = address & ~0x3FF
        if base in writes:
            assert width==4
            writes[base].append((address-base,value))
        if address==result+4 and value==MARKER:
            done.append(value)
            machine.emu_stop()

    cpu.hook_add(UC_HOOK_MEM_WRITE,observe)
    faults = []
    def fault(machine,_access,address,width,_value,_):
        faults.append((hex(machine.reg_read(UC_ARM_REG_PC)),hex(address),width))
        return False

    cpu.hook_add(UC_HOOK_MEM_UNMAPPED,fault)
    try:
        cpu.emu_start(reset,0,count=400000)
    except Exception as exc:
        raise RuntimeError((faults,writes)) from exc
    assert done==[MARKER] and read(result)==6
    assert read(RCC+0xE0)==0x1F
    assert read(RCC+0xE8)==(1|(7<<17)|(1<<30))
    assert read(RCC+0xF0)==0x32
    report = {}
    for number,base,port,tx,rx,alternate,baud,clock in ROUTES:
        divider = (clock+baud//2)//baud
        expected = [(0,0),(4,0),(8,0),(44,0),(12,divider),(0,13)]
        if number == 1:
            expected.extend([(0,12),(4,0x80),(4,0x880),(4,0x80),(0,13)])
        assert writes[base] == expected, writes
        port_address = GPIO+0x400*port
        for pin in (tx,rx):
            assert read(port_address) >> (pin*2) & 3==2
            assert read(port_address+4) >> pin & 1==0
            assert read(port_address+8) >> (pin*2) & 3==3
            assert read(port_address+12) >> (pin*2) & 3==0
            assert read(port_address+32+4*(pin//8)) >> (4*(pin%8)) & 15==alternate
        report[str(number)] = {'brr':divider,'apbHz':clock,'alternate':alternate}
    return report


def main():
    WORK.mkdir(parents=True,exist_ok=True)
    source = WORK / (NAME + '.mpas')
    extra = ('GPIOCEN_bit := 1; USART6EN_bit := 1; USART6EN_RCC_APB2ENR_bit := 1; '
             'GPIOC_AFRL := (GPIOC_AFRL and $00FFFFFF) or $77000000;')
    text = SOURCE.replace('Results[0] := 6;',extra+'\n  Results[0] := 6;')
    source.write_bytes(text.replace('\n','\r\n').encode('ascii'))
    results = {}
    for profile in ('debug','release'):
        out = WORK / profile
        built = apc.build(source,[],out,profile,target=TARGET.name,libraries=(LIBRARY,'uart-dma-registers-h7'))
        results[profile] = {'sha256':built['sha256'],'routes':verify(out)}
        print(profile,'six routes, APB1 and APB2 rates and USART write sequences verified')
    (WORK / 'results.json').write_text(json.dumps(results,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
