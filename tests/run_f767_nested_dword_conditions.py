"""Compare eager reads of nested DWord bits without using physical outputs."""

import itertools
import json

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC

import apc
from audit_aero15t_dtcm_startup import LISTING, LISTING_SHA
from run_aero15t_dtcm_profile import PROFILE, TARGET, fixtures, write_fixture
from run_f767_goz_uart import EXIT, build_machine, load, read_symbols, store
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/f767-nested-dword-conditions'
NAME = 'NestedDwordConditionProbe'
REGULATION, FLAGS, LOCK, INPUTS = 0x2000F06C, 0x2000F304, 0x2000F02C, 0x2000F000
START = 0x08005700
BRANCHES = {0x0800576E: 1, 0x0800577E: 2, 0x0800578C: 3, 0x08006C0C:1, 0x08006C4C:0}
READS = [(REGULATION,4)] + [(FLAGS,4)]*4 + [(LOCK,4),(INPUTS,4),(INPUTS,4)]
PROGRAM = '''program NestedDwordConditionProbe;
uses uMainVar,uModelData,uPerf;
var Outcome:DWord;
procedure EvaluateGate;
begin
  if MainVar.SRL2Pack.CONTROL_PULT.cpb_RegMove then begin
    if (MainVar.SRL4Pack.SafStatus2.16)
       or (MainVar.SRL4Pack.SafStatus2.17)
       or (MainVar.SRL4Pack.SafStatus2.18)
       or (MainVar.SRL4Pack.SafStatus2.19)
       or (MainVar.SRL1Pack.CONTROL_PULT.cpb_MoveLock)
       or (not FlagReady)
       or (not FlagSwitch)
    then Outcome := 1 else Outcome := 2;
  end else Outcome := 3;
end;
procedure CheckNegated;
begin
  if (not FlagReady) then Outcome := 1 else Outcome := 0;
end;
begin EvaluateGate; CheckNegated; while true do; end.
'''


def prepare():
    _,units,_,_,_ = fixtures()
    source = WORK/'inputs'/(NAME+'.mpas')
    write_fixture(source,PROGRAM)
    additions = {
        'umodeldata': '  cpb_RegMove = 2;\n  cpb_MoveLock = 19;\n',
        'uperf': '  FlagReady:sbit at MainStatus.7;\n  FlagSwitch:sbit at MainStatus.9;\n',
    }
    inputs = []
    for path in units:
        extra = additions.get(path.stem)
        if extra is None:
            inputs.append(path)
        else:
            derived = WORK/'inputs'/path.name
            write_fixture(derived,path.read_text(encoding='ascii').replace('implementation',extra+'implementation'))
            inputs.append(derived)
    return source,inputs


def observe(image, entry, words, output=None):
    cpu = build_machine(image)
    for address,value in words.items():
        store(cpu,address,value)
    events = []
    branch = []

    def memory(_cpu,_op,address,width,_value,_context):
        if address in words:
            events.append((address,width))

    def stop(machine,pc,_size,_context):
        if pc in BRANCHES:
            branch.append(BRANCHES[pc])
            machine.emu_stop()

    if output is None:
        cpu.hook_add(UC_HOOK_CODE,stop)
    cpu.hook_add(UC_HOOK_MEM_READ,memory)
    cpu.emu_start(entry|1,EXIT,count=3000)
    if output is None:
        result, = branch
    else:
        assert cpu.reg_read(UC_ARM_REG_PC) == EXIT
        result = load(cpu,output)
    return result,events


def main():
    source,units = prepare()
    archived = native({'condition':(START,0x0800576E,(0x08005858,0x0800585C,0x08005870,0x0800588C,0x08005890)),
                       'negated':(0x08006BFC,0x08006C0C,(0x08006DC4,))},
                      listing=LISTING,checksum=LISTING_SHA)
    cases = []
    for reg,flags,lock,ready,switch in itertools.product((0,1),range(16),(0,1),(0,1),(0,1)):
        words = {REGULATION:reg<<2, FLAGS:flags<<16, LOCK:lock<<19, INPUTS:(ready<<7)|(switch<<9)}
        expected = 3 if not reg else 1 if flags or lock or not (ready and switch) else 2
        reads = READS if reg else READS[:1]
        assert observe(archived,START,words) == (expected,reads)
        cases.append((words,expected,reads))
    report = {}
    for profile in ('debug','release'):
        out = WORK/profile
        result = apc.build(source,units,out,profile,target=TARGET.name,dtcm_layout=PROFILE)
        image = (out/(NAME+'.bin')).read_bytes()
        symbols = read_symbols(out/(NAME+'.symbols.txt'))
        output, = (value for name,value in symbols.items() if name.endswith('_$$_OUTCOME'))
        entry, = (value for name,value in symbols.items() if name.endswith('_$$_EVALUATEGATE'))
        for words,expected,reads in cases:
            assert observe(image,entry,words,output) == (expected,reads), (profile,words,expected,reads)
        negated, = (value for name,value in symbols.items() if name.endswith('_$$_CHECKNEGATED'))
        for ready in (0,1):
            words = {INPUTS:ready<<7}
            expected = (1-ready,[(INPUTS,4)])
            assert observe(archived,0x08006BFC,words) == expected
            assert observe(image,negated,words,output) == expected
        report[profile] = {'flashBytes':result['flashBytes'], 'sha256':result['sha256'],
                           'cases':len(cases), 'negatedCases':2}
        print(profile,len(cases),'matching branch results and ordered RAM read addresses')
    (WORK/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
