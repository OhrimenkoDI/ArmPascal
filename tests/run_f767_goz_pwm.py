"""Compare GOZ-Window PWM library paths with the pinned mPARM firmware."""

import argparse
import json
import struct
from unittest.mock import patch

import apc
import arm_emulator as arm
from audit_goz_f767_uart2_rx_dma import BIN_SHA256, FLASH, LISTING, REFERENCE, ROOT
from audit_goz_window_clock import LISTING_SHA256, PROJECT
from compat.corpus import sha, verify_snapshot
from compat.targets import get_target
from run_goz_shuttle_dtcm_profile import write_fixture
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
                               UC_ARM_REG_R2, UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7)


WORK = ROOT / 'build/f767-window-pwm'
TARGET = get_target('STM32F767ZI')
NAME = 'GozF767PwmProbe'
MARKER = 0x600D0071
CFG, PLL, TIMPRE = 0x40023808, 0x40023804, 0x4002388C
AHB1_ENABLE, APB2_ENABLE = 0x40023830, 0x40023844
TIM1, TIM4, GPIOA, GPIOB = 0x40010000, 0x40000800, 0x40020000, 0x40020400
NATIVE_HCLK_KHZ = 0x2000ED08
NATIVE_ENTRY = [0x08006DEC, 0x08006DB0, 0x08006DCC, 0x080010B8, 0x08005D5C]
NATIVE_PINS = [0x08009710, 0x080096A4, 0x08009638]


def cases():
    init_cases = [
        ('stock-4hz',4,0x940A,216000,216000000,0),
        ('stock-1hz',1,0x940A,216000,216000000,0x55555555),
        ('apb2-div1',7,0x140A,216000,216000000,0xAAAAAAAA),
        ('apb2-div4',81,0xB40A,216000,108000000,0x55555555),
        ('hsi16',16000000,0,16000,16000000,0xAAAAAAAA),
        ('period-zero',216000001,0x940A,216000,216000000,0),
        ('psc-edge',65535,0,16000,16000000,0x55555555),
    ]
    for name,freq,cfg,hclk_khz,timer_hz,fill in init_cases:
        ticks = timer_hz // freq
        yield name,0,(freq,),cfg,hclk_khz,fill,ticks//(ticks//65535 + 1),0
    for fill in (0,0x55555555,0xAAAAAAAA):
        yield f'tim1-pa9-{fill:08x}',1,(0,NATIVE_PINS[0]),0x940A,216000,fill,0,0
        yield f'tim1-cc2-duty-{fill:08x}',2,(2,0,1),0x940A,216000,fill,0,0
        yield f'tim1-cc2-invert-{fill:08x}',6,(65535,1,1),0x940A,216000,fill,0,0
        yield f'tim1-pb14-{fill:08x}',3,(NATIVE_PINS[1],),0x940A,216000,fill,0,0
        yield f'tim4-pb6-{fill:08x}',4,(0,NATIVE_PINS[2]),0x940A,216000,fill,0,0
    for name,key in [('null-pin',5),('mismatched-tim1-pin',7),('mismatched-tim4-pin',8),
                     ('unassigned-channel',9),('out-of-scope-duty-channel',10),
                     ('invalid-inversion',11),('timpre-mode',12),('freq-zero',13),('clock-invalid',14)]:
        yield name,key,(),12 if key==14 else 0x940A,216000,0,None,1 << 24 if key==12 else 0


def fixture():
    path = WORK/'fixture'/f'{NAME}.mpas'
    path.parent.mkdir(parents=True,exist_ok=True)
    write_fixture(path, f'''program {NAME};
uses GozPwmProbeInputs;
var Results: array[0..1] of DWord;
begin
  case ProbeCase of
    0,12,13,14: Results[0] := PWM_TIM1_Init(Frequency);
    1: PWM_TIM1_Start(_PWM_CHANNEL1,@_GPIO_MODULE_TIM1_PA9);
    2: PWM_TIM1_Set_Duty(2,_PWM_NON_INVERTED,_PWM_CHANNEL2);
    3: GPIO_Alternate_Function_Enable(@_GPIO_MODULE_TIM1_PB14);
    4: PWM_TIM4_Start(_PWM_CHANNEL1,@_GPIO_MODULE_TIM4_PB6);
    5: GPIO_Alternate_Function_Enable(nil);
    6: PWM_TIM1_Set_Duty(65535,_PWM_INVERTED,_PWM_CHANNEL2);
    7: PWM_TIM1_Start(_PWM_CHANNEL1,@_GPIO_MODULE_TIM1_PB14);
    8: PWM_TIM4_Start(_PWM_CHANNEL1,@_GPIO_MODULE_TIM1_PA9);
    9: PWM_TIM1_Start(_PWM_CHANNEL2,@_GPIO_MODULE_TIM1_PA9);
    10: PWM_TIM1_Set_Duty(2,_PWM_NON_INVERTED,_PWM_CHANNEL1);
    11: PWM_TIM1_Set_Duty(2,2,_PWM_CHANNEL2);
  end;
  Results[1] := ${MARKER:08X};
  while true do;
end.
''')
    inputs = path.with_name('GozPwmProbeInputs.mpas')
    write_fixture(inputs, 'unit GozPwmProbeInputs; interface var ProbeCase: Byte; Frequency: DWord; implementation end.\n')
    return path, inputs


def seed(cpu, case):
    _,_,_,cfg,_,fill,_,timpre = case
    values = {CFG:cfg, PLL:0x29403604, TIMPRE:timpre, AHB1_ENABLE:fill, APB2_ENABLE:fill}
    for port in (GPIOA, GPIOB):
        for offset in (0,4,8,12,0x20,0x24):
            values[port + offset] = fill
    for timer in (TIM1,TIM4):
        for offset in (0,0x18,0x20,0x28,0x2C,0x38,0x44):
            values[timer + offset] = fill
    for address,value in values.items():
        cpu.mem_write(address,struct.pack('<I',value))


def monitor(cpu):
    trace = []

    def access(machine,event,address,width,value,_):
        if event==arm.UC_MEM_READ:
            value = int.from_bytes(machine.mem_read(address,width),'little')
            operation = 'read'
        else:
            operation = 'write'
        trace.append((operation,address,width,value))

    cpu.hook_add(arm.UC_HOOK_MEM_READ|arm.UC_HOOK_MEM_WRITE,access,begin=0x40000000,end=0x4002FFFF)
    return trace


def native(binary, case):
    name,key,args,_,hclk_khz,_,expected,_ = case
    cpu = arm.Uc(arm.UC_ARCH_ARM,arm.UC_MODE_THUMB|arm.UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for base,size in ((FLASH,0x200000),(0x20000000,0x80000),(0x40000000,0x30000)):
        cpu.mem_map(base,size)
    cpu.mem_write(FLASH,binary)
    cpu.mem_write(NATIVE_HCLK_KHZ,struct.pack('<I',hclk_khz))
    stop = FLASH + 0x10000
    cpu.reg_write(UC_ARM_REG_SP,0x2007FFF0)
    cpu.reg_write(UC_ARM_REG_XPSR,1 << 24)
    cpu.reg_write(UC_ARM_REG_LR,stop | 1)
    for register,value in zip((UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2),args):
        cpu.reg_write(register,value)
    seed(cpu,case)
    trace = monitor(cpu)
    cpu.emu_start(NATIVE_ENTRY[2 if key==6 else key] | 1,stop,count=3000)
    assert cpu.reg_read(UC_ARM_REG_PC)==stop, name
    if key==0:
        assert cpu.reg_read(UC_ARM_REG_R0)==expected, name
    return trace


def observe(out, case):
    name,key,args,_,_,_,expected,_ = case
    symbols = {parts[2]: int(parts[0],16) for line in (out/f'{NAME}.symbols.txt').read_text().splitlines()
               if len(parts := line.split())==3}
    case_address, = (value for label,value in symbols.items() if label.endswith('_$$_PROBECASE'))
    hz_address, = (value for label,value in symbols.items() if label.endswith('_$$_FREQUENCY'))
    create = arm.Uc
    observations = []

    def instrument(*args_for_create):
        cpu = create(*args_for_create)
        emulate = cpu.emu_start

        def start(*args_for_emulation, **kwargs):
            cpu.mem_map(0x40000000,0x20000)
            cpu.mem_map(0x40023000,0x1000)
            seed(cpu,case)
            observations.append(monitor(cpu))

            def inputs(machine,_address,_width,_):
                machine.mem_write(case_address,bytes((key,)))
                hz = args[0] if key==0 else (0 if key==13 else 4)
                machine.mem_write(hz_address,struct.pack('<I',hz))

            entry = symbols['PASCALMAIN']
            cpu.hook_add(arm.UC_HOOK_CODE,inputs,begin=entry,end=entry)
            return emulate(*args_for_emulation,**kwargs)

        cpu.emu_start = start
        return cpu

    with patch.object(arm,'Uc',instrument):
        actual,_ = arm.execute_target(out,NAME,1,MARKER,TARGET,halt=expected is None)
    if expected is not None:
        assert actual==[expected], (name,expected,actual)
    return observations[0]


def normalized(trace, compiler):
    result = []
    for i, record in enumerate(trace):
        operation,address,width,value = record
        assert width==4
        if address in (CFG,PLL,TIMPRE,TIM4+0x44):
            if compiler=='arm':
                assert operation=='read' and address!=TIM4+0x44
            continue
        if (compiler=='arm' and address in (AHB1_ENABLE,APB2_ENABLE) and operation=='read'
                and i and trace[i-1]==('write',address,width,value)):
            continue
        result.append(record)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-only',action='store_true')
    opted = parser.parse_args()
    snapshot = verify_snapshot(PROJECT)
    assert sha(REFERENCE)==BIN_SHA256 and sha(LISTING)==LISTING_SHA256
    result = {'archiveSha256':BIN_SHA256,'listingSha256':LISTING_SHA256,
              'timerSourceSha256':sha(PROJECT/'Timer/uTimers.mpas'),'artifacts':{}}
    binary = REFERENCE.read_bytes()
    for pin,value in zip(NATIVE_PINS,(0x109,0x11E,0x216)):
        assert struct.unpack_from('<II',binary,pin-FLASH)==(value,0xFFFFFFFF)
        assert struct.unpack_from('<I',binary,pin-FLASH+52)==(0x1018,)
    result['native'] = {case[0]:native(binary,case) for case in cases() if case[6] is not None}
    WORK.mkdir(parents=True,exist_ok=True)
    print(len(result['native']),'mPARM PWM paths')
    if not opted.native_only:
        source, inputs = fixture()
        for profile in ('debug','release'):
            out = WORK/profile
            built = apc.build(source,[inputs],out,profile,target=TARGET.name,libraries=['pwm-goz-f767'])
            traces = {}
            for case in cases():
                name,key,_,_,_,_,expected,_ = case
                trace = observe(out,case)
                if expected is None:
                    assert all(record[0]=='read' and record[1] in (CFG,TIMPRE) for record in trace), (name,trace)
                else:
                    actual = normalized(trace,'arm')
                    original = normalized(result['native'][name],'mparm')
                    assert actual==original, (name,actual,original)
                    if key==4:
                        reserved = [row for row in result['native'][name] if row[1]==TIM4+0x44]
                        assert len(reserved)==2 and reserved[1][3]==reserved[0][3]|0x8000
                traces[name] = trace
            result['artifacts'][profile] = {'binSha256':built['sha256'],
                'disasmSha256':sha(out/f'{NAME}.disasm.txt'),'traces':traces}
            print(profile,len(traces),'PWM paths')
    assert snapshot==verify_snapshot(PROJECT) and sha(REFERENCE)==BIN_SHA256 and sha(LISTING)==LISTING_SHA256
    (WORK/'results.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
