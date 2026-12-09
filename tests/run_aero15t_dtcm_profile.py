"""Link and emulate the checked Aero15t DTCM layout using derived declarations."""

import argparse
import json
from pathlib import Path
from unittest.mock import patch

import apc
import arm_emulator as emulator
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1
from audit_aero15t_dtcm_types import project_modules
from audit_aero15t_frontend import INCLUDES, PROJECT, SNAPSHOT, UNITS
from compat import rtl
from compat.aero15t_dtcm import (MAINVAR_SHA256, OVERLAYS, PROFILE, RECORD_START, RECORD_END,
                               STORAGE_START, STORAGE_END, normalize_separator, type_declarations, verify_project)
from compat.callback_project import Module
from compat.corpus import sha, verify_snapshot
from compat.frontend import CompatibilityError, tokenize
from compat.targets import get_target
from run_crc16 import SOURCES, crc16


WORK = apc.ROOT/'build/aero15t-dtcm-profile'
TARGET = get_target('STM32F767ZI')
MARKER = 0x600D00B5
WIRE_START, WIRE_BYTES = 0x2000F0E8, 562
STATUS_WORDS = tuple(0x2000F324+16*index for index in range(9))
PANEL_BITS = (
    ('CONTROL_PULT', 0x2000F02C, 'cpb_EmergeReady', 0, 'ProbeReady', 7),
    ('CONTROL_PULT', 0x2000F02C, 'cpb_SwitchOn', 1, 'ProbeSwitch', 9),
    ('CONTROL_PULT_Service', 0x2000F030, 'cps_DoLift', 6, 'ProbeLift', 5),
    ('CONTROL_PULT_Service', 0x2000F030, 'cps_EmergeReady', 0, 'ProbeService', 6),
)


def write_fixture(path,text):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(text.replace('\n','\r\n').encode('ascii'))


def fixtures():
    archive = SNAPSHOT/'VarConst/uMainVar.mpas'
    assert sha(archive)==MAINVAR_SHA256
    raw = archive.read_bytes().decode('cp1251')
    normalized = normalize_separator(raw)
    assert len(raw)==len(normalized) and raw.count('\n')==normalized.count('\n')
    assert sum(a!=b for a,b in zip(raw,normalized))==1
    control = WORK/'derived-owner'/archive.name
    control.parent.mkdir(parents=True,exist_ok=True)
    control.write_bytes(normalized.encode('cp1251'))

    groups = {}
    for owner,declaration in type_declarations(project_modules()).values():
        groups.setdefault(owner,[]).append('  '+declaration.replace('Probe_',''))
    units = []
    for owner,types in groups.items():
        unit = WORK/'probe'/f'{owner}.mpas'
        lines = [f'unit {owner};']
        if owner=='umainvar':
            lines.append('uses uModelData, uDriveDCPC;')
        lines.extend(('type',*types))
        if owner=='umainvar':
            lines.extend(('var',
                          '  HeadMainVar: array[0..1500-1] of Byte; absolute 0x2000F000-4;',
                          '  HeadMainVar32: array[0..375-1] of DWord; absolute 0x2000F000-4;',
                          '  MainVar: tMainVar; absolute 0x2000F000;'))
        if owner=='udrivedcpc':
            lines.extend(('const','  swb_Fault = 3;'))
        if owner=='umodeldata':
            lines.append('const')
            lines.extend(f'  {name} = {bit};' for _,_,name,bit,_,_ in PANEL_BITS)
        write_fixture(unit,'\n'.join([*lines,'implementation','end.','']))
        units.append(unit)
    aliases = WORK/'probe/uperf.mpas'
    bindings = [f'  {name}: {kind}; absolute '+(f'0x2000F000+{offset};' if kind=='byte' else f'0x{RECORD_START+offset:08X};')
                for name,(offset,kind) in OVERLAYS.items()]
    write_fixture(aliases,'\n'.join(['unit uPerf;',
                  'type TProbeTimer = record Tick: Word; end;',
                  'var', *bindings, 'ProbeTimer: Word;',
                  'ProbeTimers: array[0..1] of TProbeTimer;',
                  'ProbeGateA: sbit at OutProg.24;', 'ProbeGateB: sbit at OutProg.25;',
                  *(f'{name}: sbit at MainStatus.{bit};' for _,_,_,_,name,bit in PANEL_BITS),
                  'implementation','end.','']))
    units.append(aliases)
    crc_source = SNAPSHOT/'Libs/uCRC16.mpas'
    assert sha(crc_source) == SOURCES['Aero15t']
    units.append(crc_source)

    expected,writes,statements = [],[],[]
    def read(expression,value):
        statements.append(f'  Results[{len(expected)}] := {expression};')
        expected.append(value)
    def store(expression,address,width,value):
        statements.append(f'  {expression} := ${value:X};')
        writes.append((address,width,value))
    read('DWord(@uMainVar.MainVar)',RECORD_START)
    read('SizeOf(uMainVar.MainVar)',RECORD_END-RECORD_START)
    read('DWord(@uMainVar.HeadMainVar[0])',STORAGE_START)
    read('DWord(@uMainVar.HeadMainVar32[0])',STORAGE_START)
    read('SizeOf(uMainVar.HeadMainVar)',STORAGE_END-STORAGE_START)
    read('SizeOf(uMainVar.HeadMainVar32)',STORAGE_END-STORAGE_START)
    read('DWord(@uMainVar.MainVar.SRL4Pack.SafStatus1)',RECORD_START+768)
    read('uMainVar.HeadMainVar[1499]',0)
    for name in OVERLAYS:
        read(f'DWord(uPerf.{name})',0)
    for index,(name,(offset,kind)) in enumerate(OVERLAYS.items()):
        if kind!='dword':
            continue
        value = 0xA55A0100+index
        store(f'uPerf.{name}',RECORD_START+offset,4,value)
        read(f'uMainVar.MainVar.{name}',value)
    for index,(name,(offset,kind)) in enumerate(OVERLAYS.items()):
        if kind=='byte':
            store(f'uPerf.{name}',RECORD_START+offset,1,index)
    read('uMainVar.MainVar.MainStatus',0x0C0B0A09)
    read('uMainVar.HeadMainVar32[1]',0x0C0B0A09)
    store('uMainVar.HeadMainVar32[0]',STORAGE_START,4,0xAA55CCDD)
    read('uMainVar.HeadMainVar[0]',0xDD)
    read('uMainVar.HeadMainVar[3]',0xAA)
    store('uMainVar.MainVar.SRL4Pack.SafStatus1',RECORD_START+768,4,0x11223344)
    read(f'uMainVar.HeadMainVar32[{(4+768)//4}]',0x11223344)
    read(f'uMainVar.HeadMainVar[{4+768}]',0x44)
    nested = 'MainVar.SRL4Pack.SafStatus1'
    statements.extend(('  ProbeTimer := 0;', f'  {nested}.31 := ProbeTimer = 0;'))
    writes.append((RECORD_START+768,4,0x91223344))
    read(f'uMainVar.HeadMainVar32[{(4+768)//4}]',0x91223344)
    statements.extend(('  ProbeTimers[1].Tick := 5;', f'  {nested}.2 := ProbeTimers[1].Tick = 0;'))
    writes.append((RECORD_START+768,4,0x91223340))
    read(f'uMainVar.HeadMainVar32[{(4+768)//4}]',0x91223340)
    status = 0x91223340
    for index,address in enumerate(STATUS_WORDS,1):
        bit = 22+index
        word = f'MainVar.arDriveWord[{index}].STATUS_WORD'
        for sample in (0xFFF7,0x8008):
            store(f'uMainVar.{word}',address,2,sample)
            statements.append(f'  {nested}.{bit} := ({word}.swb_Fault);')
            status = (status & ~(1 << bit)) | (((sample >> 3) & 1) << bit)
            writes.append((RECORD_START+768,4,status))
            read(f'uMainVar.HeadMainVar32[{(4+768)//4}]',status)
    main_status = 0x0C0B0A09
    for field,address,selector,source_bit,destination,target_bit in PANEL_BITS:
        value = f'MainVar.SRL1Pack.{field}'
        for sample in (0xFFFFFFFF & ~(1 << source_bit),1 << source_bit):
            store(f'uMainVar.{value}',address,4,sample)
            statements.append(f'  {destination} := {value}.{selector};')
            main_status = (main_status & ~(1 << target_bit)) | (((sample >> source_bit) & 1) << target_bit)
            writes.append((RECORD_START,4,main_status))
            read('uMainVar.MainVar.MainStatus',main_status)
    store('uMainVar.HeadMainVar[1499]',STORAGE_END-1,1,0x7B)
    read('uMainVar.HeadMainVar32[374]',0x7B000000)
    for index,value in ((0,13),(1491,13),(65529,13),(65535,13)):
        statements.extend((f'  ProbeIndex := {index};', '  StoreProbeByte;'))
        wrapped = (index+8) & 0xFFFF
        writes.append((STORAGE_START+wrapped,1,value))
        read(f'HeadMainVar[{wrapped}]',value)
    statements.append("  HeadMainVar[1499] := 'Z';")
    writes.append((STORAGE_END-1,1,90))
    read('HeadMainVar[1499]',90)
    for field,address,tag in (('Head',0x2000F0E8,'$SRL4**'), ('PackEnd',0x2000F310,'@SRL4**')):
        statements.append(f"  MainVar.SRL4Pack.{field} := '{tag}';")
        writes.extend((address+i,1,byte) for i,byte in enumerate(tag.encode('ascii')+b'\x00'))
        read(f'Byte(MainVar.SRL4Pack.{field}[1])',ord(tag[0]))
        read(f'Byte(MainVar.SRL4Pack.{field}[8])',0)
    wire_bytes = bytearray(WIRE_BYTES)
    for address,width,value in writes:
        if WIRE_START <= address and address+width <= WIRE_START+WIRE_BYTES:
            offset = address-WIRE_START
            wire_bytes[offset:offset+width] = value.to_bytes(width,'little')
    statements.append('  MainVar.SRL4Pack.crc16 := crc161(@MainVar.SRL4Pack.Head[1], SizeOf(TSRL4Pack)-2);')
    wire_crc = crc16(wire_bytes)
    writes.append((WIRE_START+WIRE_BYTES,2,wire_crc))
    read('MainVar.SRL4Pack.crc16',wire_crc)
    pressure = RECORD_START+0x400
    for channel in (1,2,3,4,0,5):
        values = (0x80+channel,0x7E,0x11,channel)
        statements.extend(f'  ProbeBytes[{i}] := {value};' for i,value in enumerate(values))
        statements.extend((f'  ProbeChannel := {channel};','  StorePressure;'))
        if not 1<=channel<=4:
            continue
        address = pressure+12*(channel-1)
        writes.extend((address+3-i,1,value) for i,value in enumerate(values))
        read(f'HeadMainVar32[{(address-STORAGE_START)//4}]',int.from_bytes(bytes(values),'big'))
    entry = WORK/'probe/AeroDTCMProfileProbe.mpas'
    write_fixture(entry,'\n'.join(['program AeroDTCMProfileProbe;', 'uses uMainVar,uPerf,uDriveDCPC,uModelData,uCRC16;',
                  f'var Results: array[0..{len(expected)}] of DWord;',
                  '    ProbeIndex: Word;',
                  '    ProbeChannel: Byte;',
                  '    ProbeBytes: array[0..3] of Byte;',
                  'procedure StorePressure;',
                  'begin case ProbeChannel of 1,2,3,4: begin',
                  '  Highest(MainVar.ArBlockDATA[ProbeChannel].Press_RAW) := ProbeBytes[0];',
                  '  Higher(MainVar.ArBlockDATA[ProbeChannel].Press_RAW) := ProbeBytes[1];',
                  '  Hi(MainVar.ArBlockDATA[ProbeChannel].Press_RAW) := ProbeBytes[2];',
                  '  Lo(MainVar.ArBlockDATA[ProbeChannel].Press_RAW) := ProbeBytes[3];',
                  'end; end; end;',
                  'procedure StoreProbeByte;',
                  'begin HeadMainVar[ProbeIndex+8] := #13; end;',
                  'begin', *statements,
                  f'  Results[{len(expected)}] := ${MARKER:X};', '  while true do;', 'end.', '']))
    return entry, units, expected, writes, sha(control)


def archived_pressure_writes():
    from audit_aero15t_dtcm_startup import LISTING, LISTING_SHA
    from run_f767_goz_uart import build_machine
    from run_goz_shuttle_timer_predicates import native

    first, last = 0x0800852E, 0x08008596
    literals = tuple(range(0x08008654, 0x0800866C, 4))
    image = native({'pressure':(first,last,literals)},listing=LISTING,checksum=LISTING_SHA)
    all_writes = []
    for channel in (1,2,3,4):
        cpu = build_machine(image)
        payload = bytes((0x80+channel,0x7E,0x11,channel))
        cpu.mem_write(0x200084DF,bytes([channel]))
        cpu.mem_write(0x2000AD63,payload)
        trace = []

        def observe(_cpu,_access,address,width,value,_data):
            trace.append((address,width,value))

        cpu.hook_add(UC_HOOK_MEM_WRITE,observe)
        cpu.emu_start(first|1,last,count=200)
        address = RECORD_START+0x400+12*(channel-1)
        assert trace == [(address+3-i,1,value) for i,value in enumerate(payload)]
        all_writes.extend(trace)
    return all_writes


def full_import_diagnostic():
    with patch.object(rtl,'ensure_compact_rtl',side_effect=AssertionError('unexpected Aero15t ARM compile')):
        try:
            apc.build(PROJECT,UNITS,WORK/'full-import','release',include_dirs=(INCLUDES,),
                      fixes=('ether-address-copies',),dtcm_layout=PROFILE)
        except CompatibilityError as error:
            assert (error.code,error.line,error.column)==('MP022',49,3),error
            return str(error).replace(str(SNAPSHOT),'$SNAPSHOT')
    raise AssertionError('Expected the next still-unsupported Aero15t timer counter-enable expression')


def guard_cases(entry,units):
    sources = {path.stem.casefold():(path,path.read_text(encoding='ascii')) for path in (entry,*units)}

    def modules(values):
        return [Module([token for token in tokenize(text,str(path)) if token.kind not in ('comment','space')],str(path))
                for path,text in values.values()]

    def reject(sources, target, reason):
        try:
            verify_project(target,modules(sources))
        except ValueError as error:
            assert reason in str(error),str(error)
        else:
            raise AssertionError(reason)

    reject(sources,'STM32F401RC','requires STM32F767ZI')
    for unit,from_text,to_text,reason in (
        ('umainvar','0..1500-1','0..1499-1','measured headmainvar view'),
        ('umainvar','mainstatus: dword','mainstatus: word','measured tMainVar graph'),
        ('uperf','0x2000F000+3','0x2000F000+2','nine DWord and four Byte uPerf overlays'),
        ('aerodtcmprofileprobe','var Results','var Rogue: Byte; absolute 0x2000EFFC;\n    Results','extra or displaced DTCM declaration'),
    ):
        path,text = sources[unit]
        assert text.count(from_text)==1
        altered = {**sources,unit:(path,text.replace(from_text,to_text))}
        reject(altered,TARGET.name,reason)
    return 5


def named_bit_guard_cases(entry, units):
    source = entry.read_text(encoding='ascii')
    word_constants = next(unit for unit in units if unit.stem=='udrivedcpc')
    dword_constants = next(unit for unit in units if unit.stem=='umodeldata')
    for label,old,new,expected in (
        ('array-bound','arDriveWord[1].STATUS_WORD.swb_Fault','arDriveWord[10].STATUS_WORD.swb_Fault',
         'sbit predicate needs a verified'),
        ('shadowing','var Results','const swb_Fault = 2; var Results',
         'one unshadowed public integer literal'),
        ('word-width','swb_Fault = 3;','swb_Fault = 16;',
         'Named Word bit must be a public integer literal in 0..15'),
        ('dword-width','cpb_EmergeReady = 0;','cpb_EmergeReady = 32;',
         'Named DWord bit must be a public integer literal in 0..31'),
    ):
        folder = WORK/'guard-inputs'/label
        if label in ('word-width','dword-width'):
            constants = word_constants if label=='word-width' else dword_constants
            replacement = folder/constants.name
            original = constants.read_text(encoding='ascii')
            assert old in original
            write_fixture(replacement,original.replace(old,new,1))
            source_path = entry
            unit_paths = [replacement if unit==constants else unit for unit in units]
        else:
            assert old in source
            source_path = folder/entry.name
            write_fixture(source_path,source.replace(old,new,1))
            unit_paths = units
        try:
            apc.build(source_path,unit_paths,WORK/'guard-builds'/label,'release',
                      target=TARGET.name,dtcm_layout=PROFILE)
        except CompatibilityError as error:
            assert error.code=='MP022' and expected in str(error), error
        else:
            raise AssertionError(f'Named Word bit accepted {label}')
    return 4


def crc_span_guard_cases(entry, units):
    source = entry.read_text(encoding='ascii')
    for label,old,new in (
        ('crc-index','@MainVar.SRL4Pack.Head[1]', '@MainVar.SRL4Pack.Head[2]'),
        ('crc-record-type','SizeOf(TSRL4Pack)-2','SizeOf(TSRL1Pack)-2'),
        ('crc-trailer-width','SizeOf(TSRL4Pack)-2','SizeOf(TSRL4Pack)-1'),
    ):
        assert source.count(old) == 1
        path = WORK/'guard-inputs'/label/entry.name
        write_fixture(path,source.replace(old,new))
        with patch.object(rtl,'ensure_compact_rtl',side_effect=AssertionError('unexpected build of unsupported CRC span')):
            try:
                apc.build(path,units,WORK/'guard-builds'/label,'release',target=TARGET.name,dtcm_layout=PROFILE)
            except CompatibilityError as error:
                assert error.code == 'MP016' and 'Char buffer elements' in str(error), error
            else:
                raise AssertionError(f'Unsupported CRC span accepted: {label}')
    return 3


def observe_bit_assignments(out, name, count):
    from arm_emulator import Uc

    symbols = {parts[2]: int(parts[0],16) for line in (out/(name+'.symbols.txt')).read_text().splitlines()
               if len(parts := line.split()) == 3}
    timer = next(value for symbol,value in symbols.items() if symbol.endswith('_$$_PROBETIMER'))
    array = next(value for symbol,value in symbols.items() if symbol.endswith('_$$_PROBETIMERS'))
    flags = RECORD_START+768
    panel_words = {address for _,address,_,_,_,_ in PANEL_BITS}
    events = []
    entry, = (value for symbol,value in symbols.items() if symbol.startswith('UCRC16_$$_CRC161$'))
    crc_calls = []

    def observe_crc(cpu, _address, _width, _context):
        crc_calls.append((cpu.reg_read(UC_ARM_REG_R0),cpu.reg_read(UC_ARM_REG_R1)))


    def memory(_, operation, address, width, value, __):
        if address in (timer, array+2, flags, RECORD_START) or address in STATUS_WORDS or address in panel_words:
            events.append((address,width,None if operation==UC_MEM_READ else value))

    def instrumented(arch, mode):
        cpu = Uc(arch,mode)
        select = cpu.ctl_set_cpu_model

        def configure(model):
            select(model)
            cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, memory)
            cpu.hook_add(UC_HOOK_CODE,observe_crc,begin=entry,end=entry)

        cpu.ctl_set_cpu_model = configure
        return cpu

    with patch.object(emulator,'Uc',instrumented):
        values, trace = emulator.execute_target(out,name,count,MARKER,TARGET,inspect_dtcm=True)
    assert crc_calls == [(WIRE_START,WIRE_BYTES)], crc_calls
    trace['crcArguments'] = crc_calls
    for address, expected in ((timer,0x91223344),(array+2,0x91223340)):
        position = events.index((flags,4,expected))
        assert events[position-2:position] == [(address,2,None),(flags,4,None)], events
    reads = [(i,event) for i,event in enumerate(events) if event[0] in STATUS_WORDS and event[2] is None]
    assert [event for _,event in reads] == [(address,2,None) for address in STATUS_WORDS for _ in range(2)]
    for position,_ in reads:
        assert events[position+1] == (flags,4,None)
        assert events[position+2][:2] == (flags,4) and events[position+2][2] is not None
    reads = [(i,event) for i,event in enumerate(events) if event[0] in panel_words and event[2] is None]
    assert [event for _,event in reads] == [(address,4,None) for _,address,_,_,_,_ in PANEL_BITS for _ in range(2)]
    for position,_ in reads:
        assert events[position+1] == (RECORD_START,4,None)
        assert events[position+2][:2] == (RECORD_START,4) and events[position+2][2] is not None
    trace['nestedBitAccesses'] = events
    return values, trace


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse',action='store_true')
    parser.add_argument('--frontend-only',action='store_true')
    args = parser.parse_args()
    snapshot, includes = verify_snapshot(SNAPSHOT), verify_snapshot(INCLUDES)
    entry,units,expected,writes,normalized = fixtures()
    hashes = {path.name:sha(path) for path in (entry,*units)}
    result = {'sourceSha256':hashes,'derivedOwnerSha256':normalized,
              'negativeCases':guard_cases(entry,units),
              'namedBitNegativeCases':named_bit_guard_cases(entry,units),
              'crcSpanNegativeCases':crc_span_guard_cases(entry,units),
              'archivedPressureWrites':archived_pressure_writes(),
              'projectDiagnostic':full_import_diagnostic(),'profiles':{}}
    stores = [(address,4,0) for address in range(STORAGE_START,STORAGE_END,4)]
    memory = bytearray(b'\xa5'*4+bytes(STORAGE_END-STORAGE_START)+b'\xa5'*4)
    for address,width,value in writes:
        offset = address-STORAGE_START+4
        memory[offset:offset+width] = value.to_bytes(width,'little')
    if not args.frontend_only:
        for profile in ('debug','release'):
            out = WORK/profile
            if not args.reuse:
                args_cli = ['build',str(entry),'--target',TARGET.name,'--profile',profile,
                            '--output',str(out),'--dtcm-layout',PROFILE]
                assert apc.main(args_cli+[v for unit in units for v in ('--unit',str(unit))])==0
            metadata = json.loads((out/'build-result.json').read_bytes())
            assert metadata['fixedDTCMRecord']=={'address':RECORD_START,'bytes':RECORD_END-RECORD_START}
            assert metadata['fixedDTCMStorage']=={'address':STORAGE_START,'bytes':STORAGE_END-STORAGE_START}
            assert metadata['dtcmLayout']==PROFILE and metadata['sha256']==sha(out/(entry.stem+'.bin'))
            with patch('compat.absolute_ram.WINDOW_START',STORAGE_START),patch('compat.absolute_ram.WINDOW_END',STORAGE_END):
                values,trace = observe_bit_assignments(out,entry.stem,len(expected))
            assert values==expected and trace['dtcmWrites']==stores+writes
            native_pressure = result['archivedPressureWrites']
            assert trace['dtcmWrites'][-len(native_pressure):]==native_pressure
            assert bytes.fromhex(trace['dtcmWithGuards'])==memory
            result['profiles'][profile] = {'sha256':metadata['sha256'],'values':values,
                                           'startupWordStores':len(stores),'programWrites':writes,
                                           'nestedBitAccesses':trace['nestedBitAccesses'],
                                           'crcArguments':trace['crcArguments']}
    assert snapshot==verify_snapshot(SNAPSHOT) and includes==verify_snapshot(INCLUDES)
    assert hashes=={path.name:sha(path) for path in (entry,*units)}
    (WORK/'results.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(len(result['profiles']),'profiles,',len(expected),'values,',len(stores),'initial word stores and',
          result['negativeCases'],'owner/placement rejections')


if __name__=='__main__':
    main()
