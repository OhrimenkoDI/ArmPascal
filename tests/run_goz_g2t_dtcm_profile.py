"""Verify the production GOZ-G2T DTCM profile and exact reset clearing."""

import argparse
import hashlib
import json
import struct

from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_FPSCR, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP

import apc
from compat import goz_g2t_dtcm as layout
from compat.corpus import verify_snapshot
from compat.string_project import StringProject
from run_dma_config import write
from run_f767_goz_uart import EXIT, build_machine, read_symbols
from run_goz_g2t_mainvar_layout import ROOT, source_graph


WORK = apc.ROOT / 'build/goz-g2t-dtcm-profile'
NAME = 'G2TDtcmProbe'


def fixture_sources(graph):
    owner = ('unit uMainVar; type\n'+graph.replace('Probe_','')+
             '\nvar MainVar:tMainVar; absolute 0x2000F000; implementation end.\n')
    units = {}
    for name,overlays in (('uPerf',layout.PERF),('uCANDrive',layout.CAN)):
        declarations = [f'{symbol}:{kind}; absolute 0x{layout.RECORD_START+offset:08X};'
                        for symbol,(offset,kind) in overlays.items()]
        units[name] = f'unit {name}; var\n'+'\n'.join(declarations)+'\nimplementation end.\n'
    units['uMainVar'] = owner
    return units


def fixtures():
    graph,_,_,_ = source_graph()
    sources = fixture_sources(graph)
    expected = [layout.RECORD_START,layout.RECORD_END-layout.RECORD_START]
    statements = ['Results[0]:=DWord(@MainVar);', 'Results[1]:=SizeOf(MainVar);']

    def read(expression,value):
        statements.append(f'Results[{len(expected)}]:={expression};')
        expected.append(value)

    for ordinal,(name,(_,kind)) in enumerate(layout.PERF.items(),1):
        read(f'DWord(uPerf.{name})',0x22 if kind=='byte' else 0)
        if kind=='byte':
            continue
        value = 0x1234+ordinal if kind!='dword' else 0x22446600+ordinal
        statements.append(f'uPerf.{name}:=${value:X};')
        read(f'DWord(MainVar.{name})',value)
    read('DWord(uCANDrive.MainStatus0)',0x22446601)
    statements.append('uCANDrive.MainStatus0:=$12657890;')
    read('MainVar.MainStatus',0x12657890)
    statements.append('uPerf.SSafetyFailure:=$A5;')
    read('uCANDrive.MainStatus0',0xA5657890)
    read('uPerf.MainStatus',0xA5657890)
    source = f'''program {NAME};
uses uMainVar,uPerf,uCANDrive;
var Results:array[0..{len(expected)-1}] of DWord;
procedure Check;
begin
{' '.join(statements)}
end;
begin Check(); while true do; end.
'''
    paths = [write(WORK/'inputs'/(name+'.mpas'),code) for name,code in sources.items()]
    main = write(WORK/'inputs'/(NAME+'.mpas'),source)
    return main,paths,expected,sources


def negative_cases(sources):
    def modules(units):
        return StringProject(list(units.values()),[name+'.mpas' for name in units]).modules

    assert layout.verify_project(layout.TARGET,modules(sources))=='uMainVar.mpas'
    variants = [
        (sources,'STM32F401RC','requires STM32F767ZI'),
        ({**sources,'uMainVar':sources['uMainVar'].replace('ai1uz1: integer','ai1uz1: word')},
         layout.TARGET,'measured graph'),
        ({**sources,'uPerf':sources['uPerf'].replace('winstateind:integer','winstateind:word')},
         layout.TARGET,'declaration of type integer'),
        ({**sources,'uCANDrive':sources['uCANDrive'].replace('0x2000F000','0x2000F004')},
         layout.TARGET,'measured ucandrive overlays'),
        ({**sources,'Extra':'unit Extra; var Unexpected:Byte; absolute 0x2000F4B7; implementation end.'},
         layout.TARGET,'extra or displaced DTCM'),
    ]
    for source,target,diagnostic in variants:
        try:
            layout.verify_project(target,modules(source))
        except ValueError as error:
            assert diagnostic in str(error),str(error)
        else:
            raise AssertionError(diagnostic)
    return len(variants)


def compile_probes(main,units,work,legacy_fpscr):
    for profile in ('debug','release'):
        apc.build(main,units,work/profile,profile,target=layout.TARGET,dtcm_layout=layout.PROFILE,
                  goz_g2t_legacy_fpscr=legacy_fpscr)


def verify(expected,work,legacy_fpscr):
    first,last = layout.RECORD_START,layout.RECORD_END
    for profile in ('debug','release'):
        folder = work/profile
        image = (folder/(NAME+'.bin')).read_bytes()
        symbols = read_symbols(folder/(NAME+'.symbols.txt'))
        goal_fpscr = layout.LEGACY_FPSCR_SET_BITS if legacy_fpscr else 0
        metadata = json.loads((folder/'build-result.json').read_text(encoding='utf-8'))
        assert metadata.get('startupFPSCRSetBits',0)==goal_fpscr
        stack, reset = struct.unpack_from('<II',image)
        cpu = build_machine(image)
        cpu.reg_write(UC_ARM_REG_SP,stack)
        cpu.reg_write(UC_ARM_REG_FPSCR,0)
        cpu.mem_write(first-4,b'\xa7'*(last-first+8))
        writes = []

        def observe(_cpu,_access,address,width,value,_):
            writes.append((address,width,value))

        hook = cpu.hook_add(UC_HOOK_MEM_WRITE,observe,begin=first-4,end=last+3)
        cpu.emu_start(reset,symbols['PASCALMAIN'],count=30000)
        assert cpu.reg_read(UC_ARM_REG_PC)==symbols['PASCALMAIN']
        assert cpu.reg_read(UC_ARM_REG_SP)==stack
        assert cpu.reg_read(UC_ARM_REG_FPSCR)==goal_fpscr
        assert writes == [(address,4,0) for address in range(first,last,4)]
        cpu.hook_del(hook)
        cpu.reg_write(UC_ARM_REG_LR,EXIT|1)
        cpu.emu_start(symbols[f'P${NAME.upper()}_$$_CHECK']|1,EXIT,count=3000)
        assert cpu.reg_read(UC_ARM_REG_PC)==EXIT and cpu.reg_read(UC_ARM_REG_SP)==stack
        results = symbols[f'U_$P${NAME.upper()}_$$_RESULTS']
        assert list(struct.unpack('<'+'I'*len(expected),cpu.mem_read(results,4*len(expected))))==expected
        assert bytes(cpu.mem_read(first-4,4))==bytes(cpu.mem_read(last,4))==b'\xa7'*4
        print(profile,len(writes),'startup stores, FPSCR',hex(goal_fpscr),'and',len(expected),'measurements. SHA-256',
              hashlib.sha256(image).hexdigest(),flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument('--compile',action='store_true')
    options.add_argument('--compile-only',action='store_true')
    options.add_argument('--prepare-only',action='store_true')
    parser.add_argument('--legacy-fpscr',action='store_true')
    args = parser.parse_args()
    work = WORK/'legacy-fpscr' if args.legacy_fpscr else WORK
    verify_snapshot(ROOT)
    main,units,expected,sources = fixtures()
    print(negative_cases(sources),'negative layout cases passed',flush=True)
    if args.compile or args.compile_only:
        compile_probes(main,units,work,args.legacy_fpscr)
    if not (args.prepare_only or args.compile_only):
        verify(expected,work,args.legacy_fpscr)
    verify_snapshot(ROOT)


if __name__ == '__main__':
    main()
