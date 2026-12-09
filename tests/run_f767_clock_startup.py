"""Verify the explicit F767 HSE-bypass 216 MHz startup from the binary vector."""

import argparse
import json
from pathlib import Path
import struct

import apc
import arm_emulator as arm
from compat.corpus import sha
from compat.targets import get_target
from run_goz_shuttle_dtcm_profile import write_fixture
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7


WORK = Path(__file__).resolve().parents[1] / 'build/f767-window-clock-startup'
TARGET = get_target('STM32F767ZI')
STARTUP = 'clock-hse8-f767'
NAME = 'ClockF767StartupProbe'
MARKER = 0x600D00BF
RCC_CR, RCC_PLL, RCC_CFG, RCC_APB1 = 0x40023800, 0x40023804, 0x40023808, 0x40023840
PWR_CR, PWR_CSR, FLASH_ACR = 0x40007000, 0x40007004, 0x40023C00
POLL_LIMIT = 262144
BASE_CFG = 0x00800000
EXPECTED = [216, 216000000, 54000000, 108000000]
FAILURES = ('active-pll', 'active-hse', 'ready-hse', 'active-switch', 'pwr-gate', 'voltage-write', 'bypass', 'hse', 'pll-write',
            'overdrive', 'overdrive-switch', 'flash', 'prescalers', 'voltage-ready', 'pll-ready', 'sysclk')


def expected_trace(failure, retained_bypass=False):
    events = []

    def read(address, value):
        events.append(('read',address,value,1))

    def write(address, value):
        events.append(('write',address,value,1))

    def confirm(phase,address,before,after):
        events.append(('read',address,before,POLL_LIMIT if failure==phase else 2))
        if failure == phase:
            return False
        read(address,after)
        return True

    hsi = 0x8883 if retained_bypass else 0x83
    base_cfg = 0 if retained_bypass else BASE_CFG
    initial_status = {'active-pll':0x03040000,'active-hse':0x00050000,'ready-hse':0x00060000}
    read(RCC_CR,hsi | initial_status.get(failure,0x00040000 if retained_bypass else 0))
    read(RCC_CFG,base_cfg | (8 if failure=='active-switch' else 0))
    if failure in (*initial_status,'active-switch'):
        return events
    read(RCC_APB1,0x4000)
    write(RCC_APB1,0x10004000)
    if not confirm('pwr-gate',RCC_APB1,0x4000,0x10004000):
        return events
    read(PWR_CR,0x4100)
    write(PWR_CR,0xC100)
    if not confirm('voltage-write',PWR_CR,0x4100,0xC100):
        return events
    write(RCC_CR,hsi | 0x00040000)
    if retained_bypass:
        read(RCC_CR,hsi | 0x00040000)
    elif not confirm('bypass',RCC_CR,hsi,hsi | 0x00040000):
        return events
    write(RCC_CR,hsi | 0x00050000)
    if not confirm('hse',RCC_CR,hsi | 0x00050000,hsi | 0x00070000):
        return events
    read(RCC_PLL,0x24003010)
    write(RCC_PLL,0x29403604)
    if not confirm('pll-write',RCC_PLL,0x24003010,0x29403604):
        return events
    write(RCC_CR,hsi | 0x01050000)
    write(PWR_CR,0x0001C100)
    if not confirm('overdrive',PWR_CSR,0,0x00010000):
        return events
    write(PWR_CR,0x0003C100)
    if not confirm('overdrive-switch',PWR_CSR,0x00010000,0x00030000):
        return events
    read(FLASH_ACR,0x202)
    write(FLASH_ACR,0x307)
    if not confirm('flash',FLASH_ACR,0x202,0x307):
        return events
    write(RCC_CFG,base_cfg | 0x9400)
    if not confirm('prescalers',RCC_CFG,base_cfg,BASE_CFG | 0x9400):
        return events
    if not confirm('voltage-ready',PWR_CSR,0x30000,0x34000):
        return events
    if not confirm('pll-ready',RCC_CR,hsi | 0x01070000,hsi | 0x03070000):
        return events
    write(RCC_CFG,base_cfg | 0x9402)
    if not confirm('sysclk',RCC_CFG,base_cfg | 0x9402,BASE_CFG | 0x940A):
        return events
    for _ in range(2):
        read(RCC_CFG,base_cfg | 0x940A)
        read(RCC_PLL,0x29403604)
    return events


def observe(out,failure,retained_bypass=False):
    events = expected_trace(failure,retained_bypass)
    trace_index, step_read = 0, 0
    barriers, stops = [], []
    symbols = {parts[2]: int(parts[0],16) for line in (out/(NAME+'.symbols.txt')).read_text().splitlines()
               if len(parts := line.split())==3}
    barrier_base = symbols['MIKROCLOCKHSE8F767_$$_COMPLETESWITCH']
    result_base, = (address for name,address in symbols.items() if name.endswith('_$$_RESULTS'))
    image = (out/(NAME+'.bin')).read_bytes()
    cpu = arm.Uc(arm.UC_ARCH_ARM,arm.UC_MODE_THUMB | arm.UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for base,size in ((TARGET.flash_base,TARGET.flash_bytes),(TARGET.ram_base,TARGET.ram_bytes),
                      (0xE000E000,0x2000),(0x40007000,0x1000),(0x40023000,0x1000)):
        cpu.mem_map(base,size)
    cpu.mem_write(TARGET.flash_base,image)
    initial_sp, reset = struct.unpack_from('<II',image)
    cpu.reg_write(UC_ARM_REG_SP,initial_sp)
    cpu.reg_write(UC_ARM_REG_XPSR,1 << 24)

    def mmio(machine,access,addr,width,value,_):
        nonlocal trace_index, step_read
        assert trace_index<len(events), (failure,trace_index,hex(addr))
        operation,address,expected,times = events[trace_index]
        assert (addr,width)==(address,4), (failure,trace_index,hex(addr),events[trace_index])
        if operation=='read':
            assert access==UC_MEM_READ, (failure,trace_index)
            if step_read==0:
                machine.mem_write(addr,struct.pack('<I',expected))
        else:
            assert access!=UC_MEM_READ and value==expected, (failure,trace_index,value,expected)
        step_read += 1
        if step_read==times:
            trace_index += 1
            step_read = 0

    def barrier(machine,address,width,_):
        assert width==4
        barriers.append(machine.mem_read(address,4).hex())

    def halt(machine,_address,_width,_):
        stops.append('halt')
        machine.emu_stop()

    def done(machine,_access,address,width,value,_):
        if (address,width,value) == (result_base+16,4,MARKER):
            stops.append('program')
            machine.emu_stop()

    for first,last in ((0x40007000,0x40007FFF),(0x40023000,0x40023FFF)):
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,mmio,begin=first,end=last)
    cpu.hook_add(UC_HOOK_CODE,barrier,begin=barrier_base,end=barrier_base+4)
    cpu.hook_add(UC_HOOK_CODE,halt,begin=symbols['_haltproc'],end=symbols['_haltproc'])
    cpu.hook_add(UC_HOOK_MEM_WRITE,done,begin=result_base+16,end=result_base+19)
    cpu.emu_start(reset,0,count=6000000)
    assert (trace_index,step_read)==(len(events),0), (failure,trace_index,step_read)
    assert stops==(['program'] if failure is None else ['halt']), (failure,stops)
    if failure is None:
        values = list(struct.unpack('<4I',cpu.mem_read(result_base,16)))
        assert values==EXPECTED
        assert barriers==['bff34f8f','bff36f8f']
    else:
        values = None
        assert not barriers
    return {'values':values, 'halted':failure is not None, 'mmio':events,'barriers':barriers}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse', action='store_true', help='Use the last verified build artifacts')
    args = parser.parse_args()
    source=WORK/'inputs'/f'{NAME}.mpas'
    source.parent.mkdir(parents=True,exist_ok=True)
    write_fixture(source, f'''program {NAME};
var Results:array[0..4] of DWord;
begin
  Results[0] := Clock_Mhz;
  APCReadF767Clock(Results[1],Results[2],Results[3]);
  Results[4] := ${MARKER:08X};
  while true do;
end.
''')
    configurations = {}
    for profile in ('debug','release'):
        out=WORK/profile
        if args.reuse:
            result = json.loads((out/'build-result.json').read_text())
            assert result['status']=='passed' and result['sha256']==sha(out/(NAME+'.bin'))
        else:
            result = apc.build(source,[],out,profile,target=TARGET.name,libraries=[STARTUP,'delay-f767'])
        configurations[profile]=result
    report = {'target':TARGET.name,'hardwareTested':False,'fixtureSha256':sha(source),'profiles':{}}
    for profile,result in configurations.items():
        out=WORK/profile
        checks={case or 'power-on':observe(out,case) for case in (None,*FAILURES)}
        checks['soft-reset-retained-bypass'] = observe(out,None,retained_bypass=True)
        report['profiles'][profile]={'binSha256':result['sha256'],'cases':checks,
                                     'disasmSha256':sha(out/(NAME+'.disasm.txt'))}
        print(profile,len(checks),'checked startup paths',flush=True)
    (WORK/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
