"""Compare the three GOZ-Shuttle channel-1 PWM starts with archived code."""
import argparse
import json
import struct

import apc
import arm_emulator as arm
from audit_f767_legacy_bench_archive import ARCHIVES, LISTINGS, SNAPSHOTS, WORK as ARCHIVE_WORK
from compat.corpus import sha, verify_snapshot
from compat.targets import get_target
from run_f767_goz_pwm import AHB1_ENABLE, GPIOA, monitor
from run_f767_goz_uart import EXIT, FLASH, build_machine, load, read_symbols, store
from run_goz_shuttle_dtcm_profile import write_fixture
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1


PROJECT = 'GOZ-Shuttle'
EXPECTED = ARCHIVES[PROJECT]
SNAPSHOT = SNAPSHOTS/PROJECT
LISTING = LISTINGS/PROJECT/'G3D.lst'
REFERENCE = ARCHIVE_WORK/PROJECT/'G3D.bin'
WORK = apc.ROOT/'build/f767-shuttle-pwm'
TARGET = get_target('STM32F767ZI')
NAME = 'GozShuttlePwmProbe'
PINS = {
    2: ('PA5',5,1,0x40000000,0x0800C394,0x0801AAF0),
    3: ('PA6',6,2,0x40000400,0x0800C2F4,0x0801AD0C),
    5: ('PA0',0,2,0x40000C00,0x0800C3B0,0x0801AD78),
}
PATTERNS = (0,0x55555555,0xAAAAAAAA,0xffffffff)
HALT = 'SYSTEM_$$_HALT$LONGINT'


def fixture():
    path = WORK/'fixtures'/f'{NAME}.mpas'
    path.parent.mkdir(parents=True,exist_ok=True)
    calls = [f'  PWM_TIM{timer}_Start(_PWM_CHANNEL1,@_GPIO_MODULE_TIM{timer}_{name});'
             for timer,(name,*_) in PINS.items()]
    write_fixture(path,'\n'.join([f'program {NAME};','begin',*calls,'  while true do;','end.','']))
    return path


def registers():
    values = {AHB1_ENABLE}
    values.update(GPIOA+offset for offset in (0,4,8,12,0x20,0x24))
    for base in (0x40000000,0x40000400,0x40000800,0x40000C00):
        values.update(base+offset for offset in (0,0x18,0x20,0x28,0x2c,0x34,0x44))
    return values


def execute(image,routine,descriptor,pattern,*,channel=0,error=None):
    cpu = build_machine(image)
    for address in registers():
        store(cpu,address,pattern)
    cpu.reg_write(UC_ARM_REG_R0,channel)
    cpu.reg_write(UC_ARM_REG_R1,descriptor)
    trace = monitor(cpu)
    cpu.emu_start(routine|1,EXIT if error is None else error,count=3000)
    if error is None:
        assert cpu.reg_read(UC_ARM_REG_PC)==EXIT
    else:
        assert cpu.reg_read(UC_ARM_REG_PC)==error and cpu.reg_read(UC_ARM_REG_R0)==205
    return trace,{address:load(cpu,address) for address in registers()}


def projected(trace,base,compiler,pattern):
    sequence = []
    reserved = []
    for index,row in enumerate(trace):
        operation,address,width,value = row
        assert width==4
        if address==base+0x44:
            reserved.append(row)
        elif (compiler=='arm' and address==AHB1_ENABLE and operation=='read'
              and index and trace[index-1]==('write',address,width,value)):
            continue
        else:
            sequence.append(row)
    if compiler=='mparm':
        assert reserved==[('read',base+0x44,4,pattern),('write',base+0x44,4,pattern|0x8000)]
    else:
        assert not reserved
    return sequence


def expected_registers(timer,pattern):
    _,pin,af,base,_,_ = PINS[timer]
    result = dict.fromkeys(registers(),pattern)
    pair = 3 << (2*pin)
    shift = 4*pin
    result.update({AHB1_ENABLE:pattern|1,
                   GPIOA:(pattern&~pair)|(2 << (2*pin)),
                   GPIOA+4:pattern&~(1 << pin),
                   GPIOA+8:pattern|pair,
                   GPIOA+12:pattern&~pair,
                   GPIOA+0x20:(pattern&~(15 << shift))|(af << shift),
                   base:pattern|1,base+0x18:(pattern&0xE4)|0x60,base+0x20:pattern|1})
    return result


def entries(symbols):
    return {timer:(symbols[f'MIKROPWMGOZF767_$$_PWM_TIM{timer}_START$BYTE$POINTER'],
                   symbols[f'TC_$MIKROPWMGOZF767_$$__GPIO_MODULE_TIM{timer}_{pin}'])
            for timer,(pin,*_) in PINS.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--native-only',action='store_true')
    modes.add_argument('--reuse',action='store_true')
    opt = parser.parse_args()
    snapshot = verify_snapshot(SNAPSHOT)
    assert sha(REFERENCE)==EXPECTED['bin'] and sha(LISTING)==EXPECTED['lst']
    image = REFERENCE.read_bytes()
    result = {'archiveSha256':EXPECTED['bin'],'listingSha256':EXPECTED['lst'],'native':{},'profiles':{}}
    for timer,(_,pin,af,base,start,descriptor) in PINS.items():
        assert struct.unpack_from('<II',image,descriptor-FLASH)==((af<<8)|pin,0xFFFFFFFF)
        assert struct.unpack_from('<I',image,descriptor-FLASH+52)==(0x1018,)
        assert struct.unpack_from('<I',image,start-FLASH+24)==(base,)
        for pattern in PATTERNS:
            trace,memory = execute(image,start,descriptor,pattern)
            expected = expected_registers(timer,pattern)
            assert all(memory[address]==value for address,value in expected.items() if address!=base+0x44)
            projected(trace,base,'mparm',pattern)
            result['native'][f'tim{timer}-{pattern:08x}'] = trace
    print(len(result['native']),'archived PWM traces')
    if not opt.native_only:
        for profile in ('debug','release'):
            out = WORK/profile
            if not opt.reuse:
                built = apc.build(fixture(),[],out,profile,target=TARGET.name,libraries=['pwm-goz-f767'])
                assert built['sha256']==sha(out/f'{NAME}.bin')
            image = (out/f'{NAME}.bin').read_bytes()
            symbols = read_symbols(out/f'{NAME}.symbols.txt')
            compiled = entries(symbols)
            report = {'sha256':sha(out/f'{NAME}.bin'),'traces':{},'rejected':[]}
            for timer,(_,_,_,base,_,_) in PINS.items():
                entry,pin = compiled[timer]
                for pattern in PATTERNS:
                    key = f'tim{timer}-{pattern:08x}'
                    trace,memory = execute(image,entry,pin,pattern)
                    assert memory==expected_registers(timer,pattern)
                    assert projected(trace,base,'arm',pattern)==projected(result['native'][key],base,'mparm',pattern)
                    report['traces'][key] = trace
                other_pin = next(other[1] for kind,other in compiled.items() if kind!=timer)
                for channel,descriptor,label in ((1,pin,'channel'),(0,other_pin,'wrong-pin'),(0,0,'nil-pin')):
                    trace,memory = execute(image,entry,descriptor,0xA5A5A5A5,channel=channel,error=symbols[HALT])
                    assert not trace and memory==dict.fromkeys(registers(),0xA5A5A5A5)
                    report['rejected'].append(f'tim{timer}-{label}')
            result['profiles'][profile] = report
            print(profile,len(report['traces']),'traces and',len(report['rejected']),'safe rejections')
    assert snapshot==verify_snapshot(SNAPSHOT) and sha(REFERENCE)==EXPECTED['bin'] and sha(LISTING)==EXPECTED['lst']
    WORK.mkdir(parents=True,exist_ok=True)
    (WORK/'results.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
