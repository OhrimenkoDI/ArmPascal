"""Measure the exact GOZ-G2T MainVar type graph without changing fixed storage."""

import argparse
import hashlib
import json
import re
import struct
from unittest.mock import patch

from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_SP

import apc
from compat import goz_g2t_primitive_with as indexed_with
from compat.aero15t_dtcm import dctm_declarations, type_graph
from compat.corpus import verify_snapshot
from compat.goz_shuttle_loadpg import G2T_FIX
from compat.record_members import definitions
from compat.records import field_spans
from run_dma_config import write
from run_f767_goz_uart import EXIT, SP, build_machine, read_symbols
from run_goz_g2t_irq_org import LISTING, LISTING_SHA, snapshot_cutoff
from test_goz_g2t_primitive_with import ROOT


WORK = apc.ROOT / 'build/goz-g2t-mainvar-layout'
NAME = 'G2TMainVarLayoutProbe'
GRAPH_SHA = '3b6f33ea8f635ce36f7200e1df21699d70787066ed0b2fd81ed06ad247cf61c0'
RECORD_START, RECORD_END = 0x2000F000, 0x2000F4B8
REFERENCE = {field:4*index for index,field in enumerate(
    ('mainstatus','inpphys','inpprog','inpmask','inpuser','outphys','outprog','outmask','outuser'))}
REFERENCE.update(winstate=36,winstateind=38,wincontrol=40,wincontrolind=42,
                 ufront1=156,ufront2=157,ufront3=158,ufront4=159)


def source_graph():
    captured = {}
    def capture(modules,applied,target):
        scopes = original(modules,applied,target)
        captured['modules'] = modules
        return scopes

    original = indexed_with.verify_project
    with patch.object(indexed_with,'verify_project',capture):
        result = snapshot_cutoff((G2T_FIX,indexed_with.FIX))
    modules = captured['modules']
    graph, types = type_graph({unit.name:unit for unit in modules if unit.is_unit})
    assert hashlib.sha256(graph.encode('utf-8')).hexdigest() == GRAPH_SHA
    owner, = [unit for unit in modules if unit.is_unit and unit.name=='umainvar']
    record, = (item for item in definitions(owner) if item['name']=='tmainvar')
    fields = [owner.keys[i] for names,_,_ in field_spans(owner.tokens,record['start'],record['end']) for i in names]
    observed = {}
    for unit in modules:
        declarations = set(dctm_declarations(unit))
        for i, token in enumerate(unit.tokens):
            if token.start not in declarations:
                continue
            name, kind = unit.keys[i-4], unit.keys[i-2]
            address = int(unit.keys[i+1],16)
            if unit.keys[i+2:i+3] == ['+']:
                address += int(unit.keys[i+3])
            observed[(unit.name,name)] = (kind,address)
    assert observed == DECLARATION_REFERENCES, observed
    return graph, types, fields, result['diagnostic']


DECLARATION_REFERENCES = {('uperf',name):('dword',RECORD_START+REFERENCE[name]) for name in (
    'mainstatus','inpphys','inpprog','inpmask','inpuser','outphys','outprog','outmask','outuser')}
DECLARATION_REFERENCES.update({('uperf',name):(kind,RECORD_START+REFERENCE[name]) for name,kind in (
    ('winstate','word'),('winstateind','integer'),('wincontrol','word'),('wincontrolind','integer'))})
DECLARATION_REFERENCES.update({('uperf','ssafetyfailure'):('byte',RECORD_START+3),
                               ('ucandrive','mainstatus0'):('dword',RECORD_START),
                               ('umainvar','mainvar'):('tmainvar',RECORD_START)})


def listing_contract():
    data = LISTING.read_bytes()
    assert hashlib.sha256(data).hexdigest()==LISTING_SHA
    text = data.decode('cp1251')
    size = RECORD_END-RECORD_START
    assert re.search(rf'^0x{RECORD_START:X}\s+\[{size}\]\s+_MainVar\s*$',text,re.M)
    assert re.search(rf'^0x{RECORD_END:X}\s+\[69632\]\s+_arPrograms\s*$',text,re.M)
    for (unit,name),(kind,address) in DECLARATION_REFERENCES.items():
        if unit=='umainvar':
            continue
        if unit=='ucandrive':
            # The listing retains the used sbit symbol rather than its storage alias.
            assert re.search(rf'^0x{address:X}\s+\[0\]\s+_sHiPosition0\s*$',text,re.M)
            continue
        width = {'byte':1,'word':2,'integer':2,'dword':4}[kind]
        assert re.search(rf'^0x{address:X}\s+\[{width}\]\s+_{name}\s*$',text,re.M|re.I), name
    for pool_addr, field in zip(range(0x0800D534,0x0800D544,4),('ufront1','ufront2','ufront3','ufront4'),strict=True):
        offset = REFERENCE[field]
        opcode = re.search(rf'^0x{pool_addr:X}\s+0x([\dA-F]+)\s+_MainVar\+{offset}\s*$',text,re.M)[1]
        assert int.from_bytes(bytes.fromhex(opcode)[2:]+bytes.fromhex(opcode)[:2],'big') == RECORD_START+offset


def fixture(graph,types,fields):
    values = [f'SizeOf({name})' for name in types]
    values.extend(f'DWord(@State.{name})-DWord(@State)' for name in fields)
    assert len(set(fields)) == len(fields) and set(REFERENCE) <= set(fields)
    statements = '\n'.join(f'Results[{i}]:={value};' for i,value in enumerate(values))
    program = write(WORK/'inputs'/(NAME+'.mpas'),f'''program {NAME};
type
{graph}
var State:Probe_tmainvar;
    Results:array[0..{len(values)-1}] of DWord;
procedure Measure;
begin
{statements}
end;
begin Measure(); while true do; end.
''')
    return program


def compile_probes(program):
    for profile in ('debug','release'):
        apc.build(program,[],WORK/profile,profile,target=indexed_with.TARGET)


def measure(types,fields):
    profiles = {}
    prefix = f'P${NAME.upper()}'
    for profile in ('debug','release'):
        folder = WORK/profile
        image = (folder/(NAME+'.bin')).read_bytes()
        symbols = read_symbols(folder/(NAME+'.symbols.txt'))
        cpu = build_machine(image,symbols)
        cpu.mem_write(RECORD_START-4,b'\xa7'*(RECORD_END-RECORD_START+8))
        entry = symbols[f'{prefix}_$$_MEASURE']
        results = symbols[f'U_${prefix}_$$_RESULTS']
        cpu.emu_start(entry|1,EXIT,count=3000)
        assert cpu.reg_read(UC_ARM_REG_PC)==EXIT and cpu.reg_read(UC_ARM_REG_SP)==SP
        assert bytes(cpu.mem_read(RECORD_START-4,RECORD_END-RECORD_START+8))==b'\xa7'*(RECORD_END-RECORD_START+8)
        values = struct.unpack_from('<'+'I'*(len(types)+len(fields)),cpu.mem_read(results,4*(len(types)+len(fields))))
        sizes = dict(zip(types,values[:len(types)],strict=True))
        offsets = dict(zip(fields,values[len(types):],strict=True))
        assert sizes['Probe_tmainvar']==RECORD_END-RECORD_START, (profile,sizes['Probe_tmainvar'])
        assert {field:offsets[field] for field in REFERENCE}==REFERENCE
        profiles[profile] = dict(sha256=hashlib.sha256(image).hexdigest(),bytes=len(image),sizes=sizes,offsets=offsets)
        print(profile,'MainVar',sizes['Probe_tmainvar'],'bytes;',len(offsets),'field offsets;',len(REFERENCE),
              'matching archive references; SHA-256',profiles[profile]['sha256'],flush=True)
    assert profiles['debug']['offsets']==profiles['release']['offsets']
    assert profiles['debug']['sizes']==profiles['release']['sizes']
    return profiles


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument('--compile',action='store_true')
    options.add_argument('--compile-only',action='store_true')
    options.add_argument('--prepare-only',action='store_true')
    args = parser.parse_args()
    verify_snapshot(ROOT)
    listing_contract()
    graph,types,fields,diagnostic = source_graph()
    program = fixture(graph,types,fields)
    if args.compile or args.compile_only:
        compile_probes(program)
    if not (args.prepare_only or args.compile_only):
        report = dict(graphSha256=GRAPH_SHA, listingSha256=LISTING_SHA, referenceOffsets=REFERENCE,
                      frontendDiagnostic=diagnostic, profiles=measure(types,fields))
        (WORK/'layout-results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(len(types),'exact type declarations;',len(fields),'fields; next diagnostic:',diagnostic)
    verify_snapshot(ROOT)


if __name__ == '__main__':
    main()
