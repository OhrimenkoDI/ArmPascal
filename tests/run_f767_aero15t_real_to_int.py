"""Compare a binary32 adjustment and signed conversion against archived Thumb."""

import itertools
import json

from unicorn.arm_const import (UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC, UC_ARM_REG_FPSCR,
                               UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_S0, UC_ARM_REG_S2, UC_ARM_REG_S5)

import apc
from audit_aero15t_dtcm_startup import LISTING, LISTING_SHA
from compat import armbuild
from compat.aero15t_real_to_int import REAL_UNIT, SERVICE_SPEEDS, UNIT, adjustment, radio_speed, radio_word, rounded_value
from compat.rtl import ensure_compact_rtl
from compat.targets import get_target
from run_f767_goz_uart import EXIT, build_machine, load, read_symbols, store
from run_f767_goz_window_legacy_math import write
from run_f767_goz_window_vector_real import SETTINGS, binary32
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/f767-aero15t-real-to-int'
NAME = 'Aero15tRealToIntProbe'
BRANCHES = {
    'Subtract': (0x08004AA4, 0x08004AC8, (0x08004BC4,0x08004BC8,0x08004BCC), 0x2000F3F8, 0x2000F430),
    'Add': (0x08004B4C, 0x08004B70, (0x08004BE8,0x08004BEC,0x08004BF0), 0x2000F3FC, 0x2000F434),
}
MODEL_COPY = (0x080059B4,0x080059C6,(0x08005A1C,0x08005A20),0x2000F050,0x2000F08C)
SERVICE = {
    1000: (0x08006CF4,0x08006CFA,(0x08006DE0,0x08006DE8)),
    500: (0x08007036,0x0800703C,(0x08007154,0x0800717C)),
}
SERVICE_DESTINATION = 0x2000F3A0
RADIO = {
    'Signed': (0x08003AA0,0x08003AC0,(0x08003BE8,0x08003C00,0x08003C04),0x2000F3A0,UC_ARM_REG_S0),
    'Unsigned': (0x080043E6,0x080043F4,(0x0800445C,),0x2000F3D0,UC_ARM_REG_S5),
}
DELTAS = tuple(binary32(value) for value in (0.0,-0.0,0.011,-0.011,0.024,-0.024,0.57,-0.57,60000000.0)) + (
    1, 0x80000001, 0x7F7FFFFF, 0x7F800000, 0xFF800000, 0x7FC12345, 0x7F800001,
)
BASES = (0, 1, -1, 300, -300, 16777217, -16777217, 2147483647, -2147483648)


def program():
    expressions = (
        ('Subtract', adjustment('Delta', '0.024', 'Previous', 'True')),
        ('Add', adjustment('Delta', '360.0/4096.0*24.0/95.0', 'Previous', 'False')),
    )
    text = [f'program {NAME};', '{$mode objfpc}{$H-}', f'uses {UNIT}, {REAL_UNIT};',
            'var Previous, Converted: LongInt; ModelReal: Single; RadioResult: Word;']
    for label,expression in expressions:
        text.extend((f'procedure Probe{label}(Delta: Single);', f'begin Converted := {expression}; end;'))
    text.extend(('procedure ProbeModelCopy;',
                 f'begin Converted := {rounded_value("ModelReal")}; end;',
                 'procedure ProbeService(Scale: Word);',
                 f'begin if Scale=1000 then Converted:={SERVICE_SPEEDS[1000]} else Converted:={SERVICE_SPEEDS[500]}; end;',
                 'procedure ProbeRadioSigned(Value: Single);',
                 f'begin Converted := {radio_speed("Value", "100000.0/60.0")}; end;',
                 'procedure ProbeRadioUnsigned(Value: Single);',
                 f'begin RadioResult := {radio_word("Value")}; end;',
                 'begin ProbeSubtract(0.0); ProbeAdd(0.0); ProbeModelCopy; ProbeService(1000);',
                 '  ProbeRadioSigned(0.0); ProbeRadioUnsigned(0.0); while true do; end.', ''))
    return '\n'.join(text)


def prepared(image, symbols=None):
    cpu = build_machine(image, symbols)
    cpu.reg_write(UC_ARM_REG_C1_C0_2,0xF00000)
    cpu.reg_write(UC_ARM_REG_FPEXC,1<<30)
    return cpu


def run(cpu, config, register, base, delta, mode):
    start, stop, source, dest = config
    store(cpu,source,base & 0xFFFFFFFF)
    store(cpu,dest,0xA5A5A5A5)
    cpu.reg_write(register,delta)
    cpu.reg_write(UC_ARM_REG_FPSCR,mode)
    cpu.reg_write(UC_ARM_REG_LR,EXIT|1)
    cpu.emu_start(start|1,stop,count=200)
    assert cpu.reg_read(UC_ARM_REG_PC) == stop
    return load(cpu,dest), cpu.reg_read(UC_ARM_REG_FPSCR)


def main():
    source = write(WORK/(NAME+'.pp'),program())
    segments = {name:row[:3] for name,row in BRANCHES.items()}
    oracle = prepared(native(segments, listing=LISTING, checksum=LISTING_SHA))
    model = prepared(native({'model':MODEL_COPY[:3]}, listing=LISTING, checksum=LISTING_SHA))
    model_cases = list(itertools.product(DELTAS,SETTINGS))
    start, stop, _, src, dst = MODEL_COPY
    model_reference = {(value,mode):run(model,(start,stop,src,dst),UC_ARM_REG_R0,value,0,mode)
                       for value,mode in model_cases}
    assert [load(oracle,row[2][0]) for row in BRANCHES.values()] == [0x3CC49BA6,0x3CB5E50D]
    samples = list(itertools.product(BRANCHES,BASES,DELTAS,SETTINGS))
    reference = {}
    for branch, base, delta, mode in samples:
        start, stop, _, src, dst = BRANCHES[branch]
        reference[branch,base,delta,mode] = run(oracle,(start,stop,src,dst),UC_ARM_REG_S2,base,delta,mode)
    service = prepared(native(SERVICE, listing=LISTING, checksum=LISTING_SHA))
    service_reference = {scale:run(service,(start,stop,SERVICE_DESTINATION,SERVICE_DESTINATION),
                                   UC_ARM_REG_R0,0,0,0)[0] for scale,(start,stop,_) in SERVICE.items()}
    assert service_reference == SERVICE_SPEEDS
    radio = prepared(native({name:row[:3] for name,row in RADIO.items()}, listing=LISTING, checksum=LISTING_SHA))
    radio_cases = list(itertools.product(RADIO,DELTAS,SETTINGS))
    radio_reference = {}
    for branch,value,mode in radio_cases:
        start,stop,_,dest,register = RADIO[branch]
        radio_reference[branch,value,mode] = run(radio,(start,stop,dest,dest),register,0,value,mode)
    report = {}
    target = get_target('STM32F767ZI')
    backend = apc.backend()
    fpu = target.hardware_fpu
    rtl = ensure_compact_rtl(backend,target.arch,fpu)
    for profile in ('debug', 'release'):
        out = WORK/profile
        cfg = {'root':apc.ROOT,'name':NAME,'source':source,'output':out,
               'compiler':apc.ROOT/'fpc-arm/source/compiler/ppcrossarm.exe','rtl':rtl,
               'board':apc.ROOT/'fpc-arm/board','unitPaths':[apc.ROOT/'compat/runtime'],
               'target':target.name,'fpu':fpu}
        result = armbuild.build(cfg,profile,backend)
        symbols = read_symbols(out/(NAME+'.symbols.txt'))
        cpu = prepared((out/(NAME+'.bin')).read_bytes(), symbols)
        prev, = (value for name,value in symbols.items() if name.endswith('_$$_PREVIOUS'))
        dest, = (value for name,value in symbols.items() if name.endswith('_$$_CONVERTED'))
        blocks = {branch:(next(value for name,value in symbols.items()
                               if name.endswith(f'_$$_PROBE{branch.upper()}$SINGLE')),EXIT,prev,dest)
                  for branch in BRANCHES}
        for key in samples:
            branch,base,delta,mode = key
            actual = run(cpu,blocks[branch],UC_ARM_REG_R0,base,delta,mode)
            assert actual == reference[key], (profile,key,actual,reference[key])
        model_source, = (value for name,value in symbols.items() if name.endswith('_$$_MODELREAL'))
        model_entry, = (value for name,value in symbols.items() if name.endswith('_$$_PROBEMODELCOPY'))
        for value,mode in model_cases:
            actual = run(cpu,(model_entry,EXIT,model_source,dest),UC_ARM_REG_R0,value,0,mode)
            assert actual == model_reference[value,mode], (profile,hex(value),hex(mode),actual)
        service_entry, = (value for name,value in symbols.items() if name.endswith('_$$_PROBESERVICE$WORD'))
        for scale, expected in service_reference.items():
            value, _ = run(cpu,(service_entry,EXIT,model_source,dest),UC_ARM_REG_R0,0,scale,0)
            assert value==expected, (profile,scale,value)
        radio_word_result, = (value for name,value in symbols.items() if name.endswith('_$$_RADIORESULT'))
        radio_blocks = {branch:(next(value for name,value in symbols.items()
                                     if name.endswith(f'_$$_PROBERADIO{branch.upper()}$SINGLE')),
                               EXIT,model_source,dest if branch=='Signed' else radio_word_result)
                        for branch in RADIO}
        for branch,value,mode in radio_cases:
            actual = run(cpu,radio_blocks[branch],UC_ARM_REG_R0,0,value,mode)
            assert actual == radio_reference[branch,value,mode], (profile,branch,hex(value),hex(mode),actual)
        report[profile] = {'observations':len(samples), 'modelCopyCases':len(model_cases),
                           'serviceValues':service_reference, 'radioCases':len(radio_cases), 'sha256':result['sha256']}
        print(profile,len(samples),'adjustments,',len(model_cases),'model copies, both service constants and',
              len(radio_cases),'signed and Word conversions match',flush=True)
    (WORK/'machine.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
