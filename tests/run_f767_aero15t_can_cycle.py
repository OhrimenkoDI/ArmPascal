"""Execute the recorded CAN counter dispatch and arithmetic without sending frames."""

import itertools
import json
import re
import struct

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_FPSCR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R2, UC_ARM_REG_S1

import apc
from audit_aero15t_dtcm_startup import LISTING, LISTING_SHA
from audit_aero15t_frontend import SNAPSHOT
from compat import armbuild
from compat.aero15t_can_cycle import UNIT, low_word_read, plan, speed_conversion
from compat.project import read_source
from compat.rtl import ensure_compact_rtl
from compat.targets import get_target
from run_f767_aero15t_real_to_int import DELTAS, prepared
from run_f767_goz_uart import load, read_symbols, store
from run_f767_goz_window_legacy_math import write
from run_f767_goz_window_vector_real import SETTINGS
from run_f767_i2c2_runtime import call
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/f767-aero15t-can-cycle'
NAME = 'Aero15tCanCycleProbe'
SOURCE = SNAPSHOT/'Driver/uCANDriveDCPC.mpas'
INPUTS = (SOURCE,SNAPSHOT/'Driver/uDriveDCPC.mpas',SNAPSHOT/'VarConst/uMainConst.mpas')
TIMER = 0x20006A20
SPEED_RESULT = 0x20070000
BRANCHES = (0x0800A504,0x0800A5B6,0x0800A600,0x0800A64E,0x0800A69A,0x0800A772,
            0x0800A7BE,0x0800A810,0x0800A85E,0x0800A8B0,0x0800A8E4,0x0800A8FC)
TICKS = (*range(835),65535)
WORDS = (0,0x0000FFFF,0xFFFF0000,0xA55A1234,0xFFFFFFFF)


def source():
    edits = {}
    originals = [read_source(path)[0] for path in INPUTS]
    plan(INPUTS, originals, edits, [])
    text = originals[0]
    for first,last,replacement in sorted(edits[SOURCE],reverse=True):
        text = text[:first]+replacement+text[last:]
    periods = [re.search(pattern,text,re.I|re.M)[0].strip() for pattern in (
        r'^\s*cCANCycle\s*=\s*\d+;', r'^\s*cCANCycleCount\s*=[^;]+;',
    )]
    cycle = re.search(r'^\s*cSyperCycle\s*=\s*\d+;',originals[2],re.I|re.M)[0].strip()
    labels = re.findall(r'^\s*(ccancyclecount\s*\*\s*\d+\s*div\s*11(?:\s*\+\s*1)?)\s*:',text,re.I|re.M)
    assert len(labels)==11
    statements = '\n'.join(f'  {label}: Result := {index};' for index,label in enumerate(labels))
    return f"""program {NAME};
{{$mode objfpc}}{{$H-}}
uses {UNIT};
const {cycle}
{chr(10).join(periods)}
var Retain: LongInt; Data: LongWord;
function Slot(Tick: Word): LongInt;
begin
  case Tick of
{statements}
  else Result := 11;
  end;
end;
function NextTick(Tick: Word): Word;
begin
  if Tick < cCANCycleCount then Inc(Tick) else Tick := 0;
  Result := Tick;
end;
function Speed(Value: Single): LongInt;
begin Result := {speed_conversion('Value')}; end;
function GuardWord(var Value: LongWord): Word;
begin Result := {low_word_read('Value')}; end;
begin Retain := Slot(0)+NextTick(0)+Speed(0.0)+GuardWord(Data); while true do; end.
"""


def references():
    image = native({'timer': (0x0800A4FA,0x0800A91C,(0x0800A928,)),
                    'speed': (0x0800A480,0x0800A494,(0x0800A6D0,)),
                    'guard': (0x08002992,0x0800299C,(0x08002A34,))},
                   listing=LISTING, checksum=LISTING_SHA)
    cpu = prepared(image)
    assert load(cpu,0x0800A6D0)==0x4B85547E
    observed = None
    def branch(machine,address,_width,_context):
        nonlocal observed
        observed = BRANCHES.index(address)
        machine.emu_stop()
    hooks = [cpu.hook_add(UC_HOOK_CODE,branch,begin=addr,end=addr) for addr in BRANCHES]
    timing = {}
    for tick in TICKS:
        observed = None
        cpu.mem_write(TIMER,struct.pack('<H',tick))
        cpu.emu_start(0x0800A4FB,0,count=120)
        assert observed is not None, tick
        cpu.emu_start(0x0800A901,0x0800A91C,count=30)
        timing[tick] = observed, struct.unpack('<H',cpu.mem_read(TIMER,2))[0]
    for hook in hooks:
        cpu.hook_del(hook)
    assert [tick for tick,(slot,_) in timing.items() if slot<11] == [1,75,151,227,302,378,454,530,605,681,757]
    assert timing[832][1] == 833 and timing[833][1] == 0
    speeds = {}
    for delta,mode in itertools.product(DELTAS,SETTINGS):
        cpu.reg_write(UC_ARM_REG_S1,delta)
        cpu.reg_write(UC_ARM_REG_R2,SPEED_RESULT)
        cpu.reg_write(UC_ARM_REG_FPSCR,mode)
        cpu.emu_start(0x0800A481,0x0800A494,count=30)
        assert cpu.reg_read(UC_ARM_REG_PC)==0x0800A494
        speeds[delta,mode] = load(cpu,SPEED_RESULT), cpu.reg_read(UC_ARM_REG_FPSCR)
    guard_data = load(cpu,0x08002A34)
    widths = []
    cpu.hook_add(UC_HOOK_MEM_READ,lambda _cpu,_kind,_addr,size,_value,_ctx: widths.append(size),
                 begin=guard_data,end=guard_data+3)
    guards = []
    for value in WORDS:
        store(cpu,guard_data,value)
        store(cpu,SPEED_RESULT+44,0xA5A50000)
        cpu.reg_write(UC_ARM_REG_R0,SPEED_RESULT)
        cpu.emu_start(0x08002993,0x0800299C,count=8)
        guards.append(load(cpu,SPEED_RESULT+44))
    assert widths == [2]*len(WORDS)
    assert guards == [0xA5A50000 | (value & 0xFFFF) for value in WORDS]
    return timing,speeds,[value & 0xFFFF for value in guards]


def main():
    entry = write(WORK/(NAME+'.pp'),source())
    timing,speeds,guards = references()
    target = get_target('STM32F767ZI')
    backend = apc.backend()
    fpu = target.hardware_fpu
    rtl = ensure_compact_rtl(backend,target.arch,fpu)
    report = {}
    for profile in ('debug','release'):
        out = WORK/profile
        cfg = {'root':apc.ROOT,'name':NAME,'source':entry,'output':out,
               'compiler':apc.ROOT/'fpc-arm/source/compiler/ppcrossarm.exe','rtl':rtl,
               'board':apc.ROOT/'fpc-arm/board','unitPaths':[apc.ROOT/'compat/runtime'],
               'target':target.name,'fpu':fpu}
        result = armbuild.build(cfg,profile,backend)
        symbols = read_symbols(out/(NAME+'.symbols.txt'))
        entries = {name:next(value for symbol,value in symbols.items() if f'_$$_{name}$' in symbol)
                   for name in ('SLOT','NEXTTICK','SPEED','GUARDWORD')}
        cpu = prepared((out/(NAME+'.bin')).read_bytes(),symbols)
        for tick,(slot,following) in timing.items():
            assert call(cpu,entries['SLOT'],tick)==slot, tick
            call(cpu,entries['NEXTTICK'],tick)
            assert cpu.reg_read(UC_ARM_REG_R0)==following, tick
        for (delta,mode),expected in speeds.items():
            cpu.reg_write(UC_ARM_REG_FPSCR,mode)
            call(cpu,entries['SPEED'],delta)
            actual = cpu.reg_read(UC_ARM_REG_R0), cpu.reg_read(UC_ARM_REG_FPSCR)
            assert actual == expected, (profile,hex(delta),hex(mode),actual,expected)
        widths = []
        cpu.hook_add(UC_HOOK_MEM_READ,lambda _cpu,_kind,_addr,size,_value,_ctx: widths.append(size),
                     begin=SPEED_RESULT,end=SPEED_RESULT+3)
        for word,expected in zip(WORDS,guards,strict=True):
            store(cpu,SPEED_RESULT,word)
            call(cpu,entries['GUARDWORD'],SPEED_RESULT)
            assert cpu.reg_read(UC_ARM_REG_R0)==expected, hex(word)
        assert widths == [2]*len(WORDS)
        report[profile] = {'tickCases':len(timing),'speedCases':len(speeds),
                           'halfwordCases':len(guards),'sha256':result['sha256']}
        print(profile,len(timing),'CAN dispatch ticks,',len(speeds),'F32 conversions and',
              len(guards),'halfword loads',flush=True)
    (WORK/'machine.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
