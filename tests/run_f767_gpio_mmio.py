"""Verify the six GPIO call addresses and native HAL_GPIO_Init RMW sequence."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
from unittest.mock import patch

from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
                     UC_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB)
from unicorn.arm_const import (UC_CPU_ARM_CORTEX_M7, UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1,
                               UC_ARM_REG_SP, UC_ARM_REG_XPSR)

import apc
from compat.frontend import translate
from compat.gpio_mmio_f767 import FIX, MODULES, OVERLAYS, PORTS, TARGET
from compat.project import read_source
from compat.targets import TARGETS
from emulator_version import engine_info
from run_goz_window_move_audit import IMAGE_SHA256


ROOT = Path(__file__).resolve().parents[1]
HAL = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet/HAL_STM32F7xx.mpas'
WORK = ROOT/'build/f767-gpio-mmio'
CORE = TARGETS[TARGET]
NATIVE_ROUTINE = 0x080014D8
RETURN = 0x0800FFF0
BUS = 0x40020000
BUS_BYTES = 0x3000
PORTS_USED = ('a','b','c','g')
CLOCK = (
    ('mmgpioa',PORTS['a'],(0x86,2,0,3,11),'0x08004B50'),
    ('mmgpiob',PORTS['b'],(0x2000,2,0,3,11),'0x08004B54'),
    ('mmgpioc',PORTS['c'],(0x32,2,0,3,11),'0x08004B58'),
    ('gpiog',PORTS['g'],(0x2800,2,0,3,11),'0x08004B5C'),
    ('mmmco1_gpio_port',PORTS['a'],(0x100,2,0,3,0),'0x08001CAC'),
    ('mmmco2_gpio_port',PORTS['c'],(0x200,2,0,3,0),'0x08001CB4'),
)
BOUNDARIES = {
    'inputPin0':(PORTS['b'],(0x1,0,1,0,0)),
    'outOdPin7':(PORTS['c'],(0x80,0x11,2,1,0)),
    'afOdPins7and8':(PORTS['g'],(0x180,0x12,2,2,15)),
    'analogPin15':(PORTS['a'],(0x8000,3,0,0,0)),
    'afAllPins':(PORTS['c'],(0xFFFF,2,1,3,1)),
}
PROGRAM = """program GPIOOverlayProbe;
uses HAL_Ethernet, HAL_STM32F7xx;
begin ExerciseEthernet; ExerciseMco; while true do; end.
"""
INIT_CONSTANTS = """  GPIO_NUMBER = 16;
  GPIO_MODE = 3;
  GPIO_MODE_OUTPUT_PP = 1;
  GPIO_MODE_AF_PP = 2;
  GPIO_MODE_OUTPUT_OD = 17;
  GPIO_MODE_AF_OD = 18;
  EXTI_MODE = $10000000;
  GPIO_MODER_MODER0 = 3;
  GPIO_OSPEEDER_OSPEEDR0 = 3;
  GPIO_OTYPER_OT_0 = 1;
  GPIO_OUTPUT_TYPE = 16;
  GPIO_PUPDR_PUPDR0 = 3;
"""


def fixtures():
    assert hashlib.sha256(HAL.read_bytes()).hexdigest() == MODULES['hal_stm32f7xx']
    raw = read_source(HAL)[0]
    device_names = {'periph_base','ahb1periph_base','apb2periph_base','syscfg',*(f'gpio{p}' for p in PORTS)}
    constants = [line.strip() for line in raw.splitlines() if ':' in line
                 and line.split(':',1)[0].strip().lower() in device_names]
    assert len(constants) == len(device_names)
    type_begin = raw.index(' TGPIO_TypeDef      =')
    type_end = raw.index(' TTIM_OCInitTypeDef',type_begin)
    block_begin = raw.index(' mmGPIOA          :')
    block_end = raw.index('// Basic Function',block_begin)
    body_begin = raw.index('Procedure HAL_GPIO_Init ( GPIOx')
    body_end = raw.index('// Usages : GPIO_PinAFConfig',body_begin)
    signature = raw[body_begin:raw.index('\r\n',body_begin)]
    local = 'GPIO_InitStruct'
    external = 'GPIO_InitStructure'

    def wrapper(name, parameter, cases):
        body = [f'procedure {name};',f'var {parameter}:TGPIO_InitTypeDef;','begin']
        for alias,_,(pins,mode,pull,speed,alternate),_ in cases:
            body.extend((f'  {parameter}.Pin:={pins}; {parameter}.Mode:={mode}; {parameter}.Pull:={pull};',
                         f'  {parameter}.Speed:={speed}; {parameter}.Alternate:={alternate};',
                         f'  HAL_GPIO_Init({"" if alias == "gpiog" else "@"}{alias}, @{parameter});'))
        return '\n'.join([*body,'end;'])

    hal = '\n'.join(['unit HAL_STM32F7xx;', 'const',*constants,INIT_CONSTANTS,'type',raw[type_begin:type_end],
                     'var',raw[block_begin:block_end],signature,'procedure ExerciseMco;','implementation',
                     'procedure __HAL_RCC_SYSCFG_CLK_ENABLE; begin Halt(217); end;',
                     raw[body_begin:body_end],wrapper('ExerciseMco',local,CLOCK[4:]),'end.',''])
    eth = '\n'.join(['unit HAL_Ethernet;','uses HAL_STM32F7xx;','procedure ExerciseEthernet;',
                     'implementation',wrapper('ExerciseEthernet',external,CLOCK[:4]),'end.',''])
    return {'GPIOOverlayProbe':PROGRAM,'HAL_STM32F7xx':hal,'HAL_Ethernet':eth}


def fixture_translate(source, path, **kwargs):
    generated,mapping = translate(source,path,**kwargs)
    if Path(path).stem == 'HAL_STM32F7xx':
        # The real option has checked these legacy typed address constants.
        # FPC needs untyped constants when another initializer refers to them.
        names = ('PERIPH_BASE','APB2PERIPH_BASE','AHB1PERIPH_BASE','SYSCFG',*(f'GPIO{p}' for p in PORTS))
        pattern = r'(?im)^(\s*(?:'+'|'.join(names)+r')\s*):\s*DWord(?=\s*=)'
        generated, count = re.subn(pattern,r'\1',generated)
        assert count == len(names)
    return generated,mapping


def initial():
    return {PORTS[port]+offset:(0x1234FFFF ^ (PORTS[port]+offset) ^ (offset*0x123456)) & 0xFFFFFFFF
            for port in PORTS_USED for offset in range(0,40,4)}


def expected(calls):
    registers = initial()
    events = []

    def rmw(address, mask, shift, value):
        previous = registers[address]
        updated = (previous & ~(mask<<shift)) | (value<<shift)
        events.extend((('read',address,4,previous),('write',address,4,updated)))
        registers[address] = updated

    for port,(pins,mode,pull,speed,alternate) in calls:
        for i in range(16):
            if not pins & (1<<i):
                continue
            if mode in (2,18):
                rmw(port+0x20+i//8*4,15,i%8*4,alternate)
            rmw(port,3,2*i,mode&3)
            if mode in (1,2,17,18):
                rmw(port+8,3,2*i,speed)
                rmw(port+4,1,i,mode>>4)
            rmw(port+12,3,2*i,pull)
    return events,registers


def observe(image,entry,calls,*,direct=False):
    cpu = Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(CORE.flash_base,0x10000)
    cpu.mem_write(CORE.flash_base,image)
    cpu.mem_map(CORE.ram_base,CORE.ram_bytes)
    cpu.mem_map(BUS,BUS_BYTES)
    for address,value in initial().items():
        cpu.mem_write(address,struct.pack('<I',value))
    for register,value in ((UC_ARM_REG_LR,RETURN|1),(UC_ARM_REG_SP,CORE.ram_base+CORE.ram_bytes-16),
                           (UC_ARM_REG_XPSR,1<<24)):
        cpu.reg_write(register,value)
    if direct:
        (port,settings), = calls
        parameter = CORE.ram_base+0x400
        cpu.mem_write(parameter,struct.pack('<5I',*settings))
        cpu.reg_write(UC_ARM_REG_R0,port)
        cpu.reg_write(UC_ARM_REG_R1,parameter)
    events,finished = [],[]

    def instruction(current,address,_width,_user):
        if address == RETURN:
            finished.append(True)
            current.emu_stop()

    def peripheral(current,access,address,width,value,_user):
        if access == UC_MEM_WRITE:
            events.append(('write',address,width,value))
        else:
            value = int.from_bytes(current.mem_read(address,width),'little')
            events.append(('read',address,width,value))

    cpu.hook_add(UC_HOOK_CODE,instruction)
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,peripheral,begin=BUS,end=BUS+BUS_BYTES-1)
    cpu.emu_start(entry|1,0,count=40000)
    assert finished, hex(entry)
    trace,registers = expected(calls)
    assert events == trace, (entry,calls,events,trace)
    assert {address:struct.unpack('<I',cpu.mem_read(address,4))[0] for address in registers} == registers
    return {'events':len(events),'traceSha256':hashlib.sha256(json.dumps(events).encode()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('native_bin',type=Path)
    args = parser.parse_args()
    native = args.native_bin.read_bytes()
    assert hashlib.sha256(native).hexdigest() == IMAGE_SHA256
    inputs = {}
    for unit,text in fixtures().items():
        path = WORK/'inputs'/f'{unit}.mpas'
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(text.replace('\r\n','\n').replace('\n','\r\n').encode('ascii'))
        inputs[unit.lower()] = path
    main = inputs.pop('gpiooverlayprobe')
    scenarios = {alias:(base,settings) for alias,base,settings,_ in CLOCK}|BOUNDARIES
    literals = {}
    for alias,address,_,site in CLOCK:
        assert struct.unpack_from('<I',native,int(site,16)-CORE.flash_base) == (address,)
        literals[alias] = {'flash':site,'address':f'0x{address:08X}'}
    old_results = {name:observe(native,NATIVE_ROUTINE,[values],direct=True) for name,values in scenarios.items()}
    report = {'target':TARGET,'hardwareTested':False,'nativeImageSha256':IMAGE_SHA256,'emulator':engine_info(),
              'nativeCallAddresses':literals,'nativeCases':old_results,'profiles':{}}
    for profile in ('debug','release'):
        out = WORK/profile
        with (patch('compat.gpio_mmio_f767.pin_sources',return_value={k:str(v) for k,v in inputs.items()}),
              patch('apc.translate',side_effect=fixture_translate)):
            built = apc.build(main,list(inputs.values()),out,profile,target=TARGET,fixes=(FIX,))
        name = main.stem
        image = (out/(name+'.bin')).read_bytes()
        symbols = [parts for line in (out/(name+'.symbols.txt')).read_text().splitlines() if len(parts:=line.split()) == 3]
        entry, = (int(parts[0],16) for parts in symbols if parts[2].startswith('HAL_STM32F7XX_$$_HAL_GPIO_INIT$'))
        assert {k:observe(image,entry,[v],direct=True) for k,v in scenarios.items()} == old_results
        wrappers = {}
        for procedure,cases in (('HAL_ETHERNET_$$_EXERCISEETHERNET',CLOCK[:4]),
                                ('HAL_STM32F7XX_$$_EXERCISEMCO',CLOCK[4:])):
            entry, = (int(parts[0],16) for parts in symbols if parts[2] == procedure)
            wrappers[procedure] = observe(image,entry,[(port,settings) for _,port,settings,_ in cases])
        for unit in ('HAL_Ethernet','HAL_STM32F7xx'):
            assert (out/'generated'/f'{unit}.pas').read_text(encoding='ascii').count('{$OPTIMIZATION NOCSE}') == 1
        asm = out/(name+'.disasm.txt')
        report['profiles'][profile] = {'binSha256':built['sha256'],'wrappers':wrappers,
                                       'matchingNativeCases':len(old_results),
                                       'disassemblySha256':hashlib.sha256(asm.read_bytes()).hexdigest()}
    (ROOT/'reports/f767-gpio-mmio-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print('Six call addresses, native GPIO read/write order and adjacent fields passed in Debug and Release')


if __name__ == '__main__':
    main()
