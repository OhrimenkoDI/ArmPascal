"""Check F767 live nominal clocks and DWT delays on mocked Cortex-M7 MMIO."""

import json
from pathlib import Path
import struct
from unittest.mock import patch

import apc
import arm_emulator as arm
from compat.corpus import sha
from compat.targets import get_target
from run_goz_shuttle_dtcm_profile import write_fixture
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ


WORK = Path(__file__).resolve().parents[1] / 'build/f767-window-delay'
TARGET = get_target('STM32F767ZI')
LIBRARY = 'delay-f767'
NAME = 'DelayF767Probe'
MARKER = 0x600D00BE
RCC_CFG, RCC_PLL = 0x40023808, 0x40023804
DEMCR, CTRL, COUNT, LAR, LSR = 0xE000EDFC, 0xE0001000, 0xE0001004, 0xE0001FB0, 0xE0001FB4
TRACE, KEY = 0x01000000, 0xC5ACCE55


def read(address, value):
    return ('read', address, 4, value & 0xFFFFFFFF)


def write(address, value):
    return ('write', address, 4, value)


def initialisation(lock, demcr=0x100, ctrl=0x1000):
    actions = [read(DEMCR, demcr)]
    if not demcr & TRACE:
        actions += [write(DEMCR, demcr | TRACE), ('dsb',)]
    actions += [read(CTRL, ctrl), read(LSR, lock)]
    if lock & 3 == 3:
        actions += [write(LAR, KEY), ('dsb',)]
    return actions + [write(CTRL, ctrl | 1), ('dsb',), read(CTRL, ctrl | 1)]


def wait(start, cycles):
    return [read(COUNT,start), read(COUNT,start+cycles-1), read(COUNT,start+cycles)]


def ordinary(name, config, pll, rates, lock):
    ahb, _, _ = rates
    suffix = [read(RCC_CFG,config)] + ([read(RCC_PLL,pll)] if pll is not None else [])
    result = [ahb//1000000, *rates]
    now = 0xFFF80000
    events = suffix*2
    for i, chunks in enumerate(((1,), (50,), (1000,1000,1000,1000,95))):
        events.extend(suffix)
        events.extend(initialisation(lock) if i==0 else [read(DEMCR,0x01000100),read(CTRL,0x1001)])
        for chunk in chunks:
            cycles = (ahb*chunk+999)//1000
            events.extend(wait(now,cycles))
            now += cycles+15
    return (name, events, result)


def scenarios():
    stock = [read(RCC_CFG,0x940A), read(RCC_PLL,0x29403604)]
    clk = stock * 3
    on = [read(DEMCR,TRACE),read(CTRL,1)]
    return [
        ordinary('stock-hse8-pll-216mhz',0x940A,0x29403604,(216000000,54000000,108000000),3),
        ordinary('hsi16-ahb-half-apb1-half',0x1080,None,(8000000,4000000,8000000),1),
        ordinary('hse8-direct',0x0005,None,(8000000,8000000,8000000),0),
        ordinary('hsi16-pll120',0x940A,8|(120<<6),(120000000,30000000,60000000),0),
        ('invalid-active-source', [read(RCC_CFG,12)], None),
        ('invalid-pll-m', [read(RCC_CFG,0x940A),read(RCC_PLL,0x29403600)], None),
        ('counter-not-implemented', clk+[read(DEMCR,TRACE),read(CTRL,0x02000000)], None),
        ('counter-locked-after-enable', clk+initialisation(3,demcr=TRACE)[:-1]+[read(CTRL,0x1000)], None),
        ('counter-stalled', clk+on+[read(COUNT,100)]*33, None),
    ]


def fixture():
    folder = WORK / 'inputs'
    folder.mkdir(parents=True, exist_ok=True)
    source = folder / (NAME + '.mpas')
    write_fixture(source, f'''program {NAME};
var Results:array[0..4] of DWord;
begin
  Results[0] := Clock_Mhz;
  APCReadF767Clock(Results[1],Results[2],Results[3]);
  Delay_ms(0);
  Delay_ms(1);
  Delay_ms(50);
  Delay_ms(4095);
  Results[4] := ${MARKER:08X};
  while true do;
end.
''')
    return source


def observe(out, events, expected):
    original = arm.Uc
    actual_trace = []
    barrier, = (int(parts[0],16) for line in (out/(NAME+'.symbols.txt')).read_text().splitlines()
                if len(parts := line.split())==3 and parts[2]=='MIKRODELAYF767_$$_COMPLETEDWTENABLE')

    def check(event):
        index = len(actual_trace)
        assert index < len(events) and events[index] == event, (index, event, events[index:index+1])
        actual_trace.append(event)

    def create(*args):
        cpu = original(*args)
        emulate = cpu.emu_start

        def mmio(machine,access,addr,width,value,_):
            if access == UC_MEM_READ:
                index = len(actual_trace)
                assert index < len(events) and events[index][:3] == ('read',addr,width), (index,hex(addr),events[index:index+1])
                value = events[index][3]
                machine.mem_write(addr,struct.pack('<I',value))
                check(('read',addr,width,value))
            else:
                check(('write',addr,width,value))

        def instruction(machine,pc,width,_):
            assert width == 4 and bytes(machine.mem_read(pc,4)) == b'\xBF\xF3\x4F\x8F'
            check(('dsb',))

        def start(*args, **kwargs):
            cpu.mem_map(0xE0001000,0x1000)
            cpu.mem_map(0x40023000,0x1000)
            for first,last in ((0xE0001000,0xE0001FFF),(DEMCR,DEMCR+3),(0x40023000,0x40023FFF)):
                cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,mmio,begin=first,end=last)
            cpu.hook_add(UC_HOOK_CODE,instruction,begin=barrier,end=barrier)
            return emulate(*args, **kwargs)

        cpu.emu_start = start
        return cpu

    with patch.object(arm,'Uc',create):
        values, _ = arm.execute_target(out,NAME,4,MARKER,TARGET,halt=expected is None)
    if expected is not None:
        assert values == expected, values
    assert actual_trace == events, (len(actual_trace),len(events))
    return {'values': values if expected is not None else None, 'halted': expected is None, 'trace':actual_trace}


def main():
    source = fixture()
    report = {'target':TARGET.name,'hardwareTested':False,'fixtureSha256':sha(source),'profiles':{}}
    for profile in ('debug','release'):
        out = WORK / profile
        result = apc.build(source, [], out, profile, target=TARGET.name, libraries=[LIBRARY])
        disassembly = out/(NAME+'.disasm.txt')
        checks = {name:observe(out,events,expected) for name,events,expected in scenarios()}
        report['profiles'][profile] = {'binSha256':result['sha256'],'disasmSha256':sha(disassembly),'cases':checks}
        print(profile,len(checks),'checked clock/delay cases')
    (WORK/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
