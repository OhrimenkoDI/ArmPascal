"""Compare TIM2/3/5 CEN accesses with the archived GOZ-Shuttle ARM code."""
import argparse
import itertools

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0

import apc
from audit_shuttle_mainvar import TARGET
from compat.corpus import sha
from run_f767_goz_uart import EXIT, build_machine, load, read_symbols, store
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/f767-shuttle-timer-cen'
INPUT, STATE = 0x2000F028, 0x2000F0C0
TIMERS = {2:0x40000000, 3:0x40000400, 5:0x40000C00}
NATIVE_NO_READY = 0x08010326
CONDITION = 'READY'
BLOCKS = {
    CONDITION: (0x080102CE, 0x08010332, (0x080103AC,0x080103C0,0x080103C4,0x080103EC)),
    'CLEAR2': (0x0800775E,0x08007768,(0x08007994,)),
    'CLEAR3': (0x08007486,0x08007490,(0x08007650,)),
    'CLEAR5': (0x0800772C,0x08007736,(0x0800797C,)),
    'SET2': (0x080077A6,0x080077B0,(0x08007994,)),
    'SET3': (0x080074CE,0x080074D8,(0x08007650,)),
    'SET5': (0x08007796,0x080077A0,(0x0800797C,)),
}
SOURCE = """program ShuttleCenProbe;
var
  InpUARTProg:DWord; absolute 0x2000F028;
  ServoLift_ZSP:sbit at InpUARTProg.18;
  ServoLift_INP:sbit at InpUARTProg.20;
  StateLo:DWord;
function ProbeReady:Byte;
begin
  Result:=0;
  if (ServoLift_ZSP=1) and (ServoLift_INP=1) and (TIM3_CR1.CEN=0) then begin
    inc(StateLo);
    Result:=1;
  end;
end;
@WRITERS@
begin
  StateLo:=ProbeReady;
  @CALLS@
  while true do;
end.
"""


def fixture():
    routines = []
    calls = []
    for kind in BLOCKS:
        if kind == CONDITION:
            continue
        name = f'Probe{kind}'
        bit = int(kind.startswith('SET'))
        timer = kind[-1]
        routines.append(f'procedure {name};\nbegin TIM{timer}_CR1.CEN:={bit}; end;')
        calls.append(name+';')
    source = SOURCE.replace('@WRITERS@','\n'.join(routines)).replace('@CALLS@',' '.join(calls))
    inputs = WORK / 'inputs'
    inputs.mkdir(parents=True,exist_ok=True)
    file = inputs/'ShuttleCenProbe.mpas'
    file.write_bytes(source.replace('\n','\r\n').encode('ascii'))
    return file


def run(image, symbols, kind, seed):
    cpu = build_machine(image, symbols)
    state = STATE if symbols is None else symbols['U_$P$SHUTTLECENPROBE_$$_STATELO']
    fields = {'input': INPUT, 'state': state}
    fields.update({str(timer): address for timer, address in TIMERS.items()})
    by_address = {address:name for name,address in fields.items()}
    for name,address in fields.items():
        store(cpu,address,seed.get(name,0x76540081))
    ready = kind==CONDITION
    if symbols is None:
        start, stop, _ = BLOCKS[kind]
    else:
        start = symbols['P$SHUTTLECENPROBE_$$_PROBE'+kind+('$$BYTE' if ready else '')]
        stop = EXIT
    events = []

    def memory(core, access, address, width, value, _):
        assert width==4, (address,width)
        if access==UC_MEM_READ:
            events.append((by_address[address], 'read', load(core,address)))
        else:
            events.append((by_address[address], 'write', value))

    for address in fields.values():
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,memory,begin=address,end=address+3)
    if symbols is None and ready:
        cpu.hook_add(UC_HOOK_CODE,lambda core,*_:core.emu_stop(),begin=NATIVE_NO_READY,end=NATIVE_NO_READY)
    cpu.emu_start(start|1,stop,count=2000)
    pc = cpu.reg_read(UC_ARM_REG_PC)
    if symbols is None and ready:
        assert pc in (stop,NATIVE_NO_READY)
        result = int(pc==stop)
    else:
        assert pc==stop
        result = int(cpu.reg_read(UC_ARM_REG_R0)&255) if ready else None
    return result, events


def cases():
    for zsp, inp, cen in itertools.product((0,1), repeat=3):
        value = (zsp<<18)|(inp<<20)
        control = 0xA56C10B0|cen
        trace = [('input','read',value), ('input','read',value), ('3','read',control)]
        proceed = int(zsp and inp and not cen)
        if proceed:
            trace.extend((('state','read',227),('state','write',228)))
        yield CONDITION, {'input':value,'3':control,'state':227}, (proceed,trace)
    for kind in BLOCKS:
        if kind != CONDITION:
            timer = kind[-1]
            for pattern in (0,1,0x18008000,0x02800181,0xffffffff):
                changed = (pattern & ~1)|int(kind.startswith('SET'))
                yield kind, {timer:pattern}, (None, [(timer,'read',pattern),(timer,'write',changed)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse',action='store_true')
    args = parser.parse_args()
    source = fixture()
    reference = native(BLOCKS)
    for profile in ('debug','release'):
        out = WORK/profile
        if not args.reuse:
            apc.build(source, [], out, profile, target=TARGET.name)
        binary = out/(source.stem+'.bin')
        image = binary.read_bytes()
        symbols = read_symbols(out/(source.stem+'.symbols.txt'))
        total = 0
        for kind, seed, expected in cases():
            archived = run(reference,None,kind,seed)
            assert archived==expected, (kind,seed,archived,expected)
            candidate = run(image,symbols,kind,seed)
            assert candidate==archived, (kind,seed,candidate,archived)
            total += 1
        print(profile,total,'matching 32-bit memory traces',sha(binary))


if __name__=='__main__':
    main()
