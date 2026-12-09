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
BRANCHES = {0x0800576E: 1, 0x0800577E: 2, 0x0800578C: 3, 0x08006C0C:1, 0x08006C4C:0,
            0x0800538C:1, 0x08005450:0, 0x08003D74:1, 0x08003DCA:0, 0x0800D85C:1, 0x0800D87C:0}
READS = [(REGULATION,4)] + [(FLAGS,4)]*4 + [(LOCK,4),(INPUTS,4),(INPUTS,4)]
PROGRAM = '''program NestedDwordConditionProbe;
uses uMainVar,uModelData,uPerf,uGraphCapture;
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
procedure NamedThree;
begin
  if MainVar.SRL2Pack.CONTROL_PULT.cpb_EmergeReady
     and MainVar.SRL2Pack.CONTROL_PULT.cpb_SwitchOn
     and MainVar.SRL2Pack.CONTROL_PULT.cpb_RegMove
  then Outcome := 1 else Outcome := 0;
end;
procedure NamedFour;
begin
  if (MainVar.SRL2Pack.CONTROL_PULT.cpb_Hidro1)
     and (MainVar.SRL2Pack.CONTROL_PULT.cpb_Hidro3)
     and (MainVar.SRL2Pack.CONTROL_PULT.cpb_Hidro5)
     and (MainVar.SRL2Pack.CONTROL_PULT.cpb_Hidro7)
  then Outcome := 1 else Outcome := 0;
end;
procedure Mixed;
begin
  if (MainVar.SRL1Pack.CONTROL_PULT<>0) and (MainVar.SRL1Pack.CONTROL_PULT.cpb_RegMove=1)
  then Outcome := 1 else Outcome := 0;
end;
procedure NamedArgument;
begin
  PGAddDATA(3, MainVar.SRL1Pack.CONTROL_PULT.cpb_RegMove);
  Outcome := Capture;
end;
begin EvaluateGate; CheckNegated; NamedThree; NamedFour; Mixed; NamedArgument; while true do; end.
'''


def prepare():
    _,units,_,_,_ = fixtures()
    source = WORK/'inputs'/(NAME+'.mpas')
    write_fixture(source,PROGRAM)
    additions = {
        'umodeldata': '  cpb_RegMove = 2;\n  cpb_MoveLock = 19;\n  cpb_Hidro1 = 8;\n  cpb_Hidro3 = 10;\n  cpb_Hidro5 = 12;\n  cpb_Hidro7 = 14;\n',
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
    capture = WORK/'inputs/uGraphCapture.mpas'
    write_fixture(capture, """unit uGraphCapture;
var Capture: DWord;
procedure PGAddDATA(Channel: Byte; Value: Integer);
implementation
procedure PGAddDATA(Channel: Byte; Value: Integer);
begin Capture := Channel * 2 + Value; end;
end.
""")
    return source,[*inputs,capture]


def observe(image, entry, words, output=None, *, changing=()):
    cpu = build_machine(image)
    for address,value in words.items():
        store(cpu,address,value)
    events = []
    branch = []

    def memory(_cpu,_op,address,width,_value,_context):
        if address in words:
            if changing:
                store(_cpu,address,changing[len(events)])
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
                       'negated':(0x08006BFC,0x08006C0C,(0x08006DC4,)),
                       'three':(0x08005362,0x0800538C,(0x08005558,)),
                       'four':(0x08003D40,0x08003D74,(0x08003F08,)),
                       'mixed':(0x0800D830,0x0800D85C,(0x0800D8D4,))},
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
        for label,start,bits in (('NAMEDTHREE',0x08005362,(0,1,2)),('NAMEDFOUR',0x08003D40,(8,10,12,14))):
            named = next(value for name,value in symbols.items() if name.endswith('_$$_'+label))
            for values in itertools.product((0,1),repeat=len(bits)):
                words = {REGULATION:sum(value<<bit for value,bit in zip(values,bits,strict=True))}
                expected = (int(all(values)), [(REGULATION,4)]*len(bits))
                assert observe(archived,start,words) == expected
                assert observe(image,named,words,output) == expected
            changes = tuple(1<<bit for bit in bits)
            reads = [(REGULATION,4)]*len(bits)
            assert observe(archived,start,{REGULATION:0},changing=changes) == (0,reads)
            assert observe(image,named,{REGULATION:0},output,changing=changes) == (1,reads)
        mixed, = (value for name,value in symbols.items() if name.endswith('_$$_MIXED'))
        named_argument, = (value for name,value in symbols.items() if name.endswith('_$$_NAMEDARGUMENT'))
        for word in (0, 1, 4, 0x80000000, 0x80000004, 0xFFFFFFFF):
            words = {LOCK: word}
            ordinal = (word >> 2) & 1
            expected = (ordinal, [(LOCK,4)]*2)
            assert observe(archived,0x0800D830,words) == expected
            assert observe(image,mixed,words,output) == expected
            assert observe(image,named_argument,words,output) == (6 + ordinal, [(LOCK,4)])
        changes = (1, 4)
        expected = (1, [(LOCK,4)]*2)
        assert observe(archived,0x0800D830,{LOCK:0},changing=changes) == expected
        assert observe(image,mixed,{LOCK:0},output,changing=changes) == expected
        report[profile] = {'mixedCases':7, 'namedArgumentCases':6, 'namedGroupCases':24, 'changingWordCases':2, 'flashBytes':result['flashBytes'], 'sha256':result['sha256'],
                           'cases':len(cases), 'negatedCases':2}
        print(profile,len(cases),'matching branch results and ordered RAM read addresses')
    (WORK/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
