"""Link and emulate the checked Aero15t DTCM layout using derived declarations."""

import argparse
import json
from pathlib import Path
from unittest.mock import patch

import apc
from arm_emulator import execute_target
from audit_aero15t_dtcm_types import project_modules
from audit_aero15t_frontend import INCLUDES, PROJECT, SNAPSHOT, UNITS
from compat import rtl
from compat.aero15t_dtcm import (MAINVAR_SHA256, OVERLAYS, PROFILE, RECORD_START, RECORD_END,
                               STORAGE_START, STORAGE_END, normalize_separator, type_declarations, verify_project)
from compat.callback_project import Module
from compat.corpus import sha, verify_snapshot
from compat.frontend import CompatibilityError, tokenize
from compat.targets import get_target


WORK = apc.ROOT/'build/aero15t-dtcm-profile'
TARGET = get_target('STM32F767ZI')
MARKER = 0x600D00B5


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
        write_fixture(unit,'\n'.join([*lines,'implementation','end.','']))
        units.append(unit)
    aliases = WORK/'probe/uperf.mpas'
    bindings = [f'  {name}: {kind}; absolute '+(f'0x2000F000+{offset};' if kind=='byte' else f'0x{RECORD_START+offset:08X};')
                for name,(offset,kind) in OVERLAYS.items()]
    write_fixture(aliases,'\n'.join(['unit uPerf;','var',*bindings,'implementation','end.','']))
    units.append(aliases)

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
    store('uMainVar.HeadMainVar[1499]',STORAGE_END-1,1,0x7B)
    read('uMainVar.HeadMainVar32[374]',0x7B000000)
    entry = WORK/'probe/AeroDTCMProfileProbe.mpas'
    write_fixture(entry,'\n'.join(['program AeroDTCMProfileProbe;', 'uses uMainVar,uPerf;',
                  f'var Results: array[0..{len(expected)}] of DWord;', 'begin', *statements,
                  f'  Results[{len(expected)}] := ${MARKER:X};', '  while true do;', 'end.', '']))
    return entry, units, expected, writes, sha(control)


def full_import_diagnostic():
    with patch.object(rtl,'ensure_compact_rtl',side_effect=AssertionError('unexpected Aero15t ARM compile')):
        try:
            apc.build(PROJECT,UNITS,WORK/'full-import','release',include_dirs=(INCLUDES,),
                      fixes=('ether-address-copies',),dtcm_layout=PROFILE)
        except CompatibilityError as error:
            assert (error.code,error.line,error.column)==('MP022',135,20),error
            return str(error).replace(str(SNAPSHOT),'$SNAPSHOT')
    raise AssertionError('Expected the next still-unsupported Aero15t bit-field write')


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse',action='store_true')
    parser.add_argument('--frontend-only',action='store_true')
    args = parser.parse_args()
    snapshot, includes = verify_snapshot(SNAPSHOT), verify_snapshot(INCLUDES)
    entry,units,expected,writes,normalized = fixtures()
    hashes = {path.name:sha(path) for path in (entry,*units)}
    result = {'sourceSha256':hashes,'derivedOwnerSha256':normalized,
              'negativeCases':guard_cases(entry,units),'projectDiagnostic':full_import_diagnostic(),'profiles':{}}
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
                values,trace = execute_target(out,entry.stem,len(expected),MARKER,TARGET,inspect_dtcm=True)
            assert values==expected and trace['dtcmWrites']==stores+writes
            assert bytes.fromhex(trace['dtcmWithGuards'])==memory
            result['profiles'][profile] = {'sha256':metadata['sha256'],'values':values,
                                           'startupWordStores':len(stores),'programWrites':writes}
    assert snapshot==verify_snapshot(SNAPSHOT) and includes==verify_snapshot(INCLUDES)
    assert hashes=={path.name:sha(path) for path in (entry,*units)}
    (WORK/'results.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(len(result['profiles']),'profiles,',len(expected),'values,',len(stores),'initial word stores and',
          result['negativeCases'],'owner/placement rejections')


if __name__=='__main__':
    main()
