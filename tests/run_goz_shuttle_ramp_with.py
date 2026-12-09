"""Check six pinned RampData scopes with inert record-only callees."""
import argparse
import json
from unittest.mock import patch

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.callback_project import Module
from compat.corpus import sha, verify_snapshot
from compat.frontend import tokenize
from compat.device_flags import KNOWN_PREDEFINED, predefined_flags
from compat.goz_shuttle_ramp_with import (FIELD_SEQUENCE, MODULES, OWNERS, STATE_NUMBERS, TARGET,
                                         apply_project, explicit_field_edits, plan, verified_scopes, verify_project)
from compat.includes import IncludeResolver
from compat.preprocessor import flags_from_pld, preprocess, source_location
from compat.project import build_inputs, read_source
from compat.targets import get_target
from run_f767_shuttle_pwm import SNAPSHOT
from run_goz_shuttle_dtcm_profile import INCLUDES, write_fixture
from run_record_strings import native_values


WORK = apc.ROOT/'build/f767-shuttle-ramp-with/expanded'
TARGET = get_target(TARGET)
NAME = 'RampRecordProbe'
MARKER = 0x600D1122
S32_MIN = -0x80000000
S32_MAX = 0x7FFFFFFF
TERMS = (((7,-5,9),(-13,15,S32_MIN)),
         ((-7,1,-1),(27,-25,19)),
         ((S32_MIN,-3,S32_MAX),(S32_MAX,S32_MIN,S32_MIN)))
CASES = [(state,state,state,False) for state in (0,1,2,3,4,255)]+[
    (4,4,4,True),(1,3,2,False),(3,2,1,False),(2,1,3,False)]


def tokens(source,path):
    return [token for token in tokenize(source,str(path)) if token.kind not in ('comment','space','directive')]


def apply(source,edits):
    for first,last,replacement in sorted(edits,reverse=True):
        source=source[:first]+replacement+source[last:]
    return source


def guard_cases(modules,texts,selected,drive,scopes):
    def reject(expected,check):
        try:
            check()
        except ValueError as error:
            assert expected in str(error),str(error)
        else:
            raise AssertionError(expected)

    def modified(module,index,replacement):
        token = module.tokens[index]
        source = texts[modules.index(module)]
        source = source[:token.start]+replacement+source[token.end:]
        return Module(tokens(source,module.path),module.path)

    reject('requires STM32F767ZI',lambda:verify_project(modules,selected,'STM32F401RC'))
    starts = list(scopes)
    wrong_owner = modified(drive,starts[0]+1,'srdR')
    reject('altered RampData WITH',lambda:verified_scopes(wrong_owner))
    division = drive.keys.index('div',starts[0],scopes[starts[0]].end)
    wrong_division = modified(drive,division+1,'3')
    reject('altered RampData WITH',lambda:verified_scopes(wrong_division))
    field = drive.keys.index('accel_count')
    changed_type = modified(drive,field+2,'DWord')
    reject('plain 84-byte RampData layout',lambda:verified_scopes(changed_type))
    perf, = (module for module in modules if module.name=='uperf')
    alias = next(i for i in range(len(perf.keys)-8)
                 if perf.keys[i:i+8]=='mstrackgoon : sbit at mainstatus . 1 ;'.split())
    wrong_alias = modified(perf,alias+6,'2')
    replaced = [wrong_alias if module is perf else module for module in modules]
    reject('fixed MainStatus bit 1 alias',lambda:verify_project(replaced,selected,TARGET.name))
    return 5


def setup_source():
    inputs,flag_files,_,_ = build_inputs(SNAPSHOT/'G3D.mppar')
    flags = predefined_flags(TARGET.name)
    for path in flag_files:
        flags |= flags_from_pld(read_source(path)[0],str(path))
    loader = IncludeResolver({path.parent for path in inputs},(INCLUDES,))
    prepared = [preprocess(read_source(path)[0],str(path),flags,include_loader=loader,
                           known_flags=KNOWN_PREDEFINED) for path in inputs]
    texts = [text for text,_ in prepared]
    modules = [Module(tokens(text,path),str(path)) for path,text in zip(inputs,texts)]
    paths = [path for path in inputs if path.stem.casefold() in MODULES]
    selected = plan(paths,[read_source(path)[0] for path in paths])
    drive,scopes = verify_project(modules,selected,TARGET.name)
    edits = explicit_field_edits(drive,scopes)
    slots = list(scopes.values())
    assert len(edits)==54
    changed = apply_project(prepared,inputs,[selected],TARGET.name)
    index = modules.index(drive)
    assert all(older==newer for slot,(older,newer) in enumerate(zip(prepared,changed)) if slot!=index)
    original,old_info = prepared[index]
    lowered,new_info = changed[index]
    assert original.count('\n')==lowered.count('\n')
    assert [t.text for t in tokens(lowered,drive.path)]==[
        t.text for t in tokens(apply(original,edits),drive.path)]

    def mapped(info,text,offset):
        return source_location(info,text.count('\n',0,offset)+1,offset-text.rfind('\n',0,offset))

    displacement = 0
    for start,end,prefix in sorted(edits):
        if start==end:
            location = mapped(old_info,original,start)
            assert mapped(new_info,lowered,start+displacement)==location
            displacement += len(prefix)
            assert mapped(new_info,lowered,start+displacement)==location

    stop = tuple(' '.join(t.text for t in drive.tokens[scope.start:scope.end+2]) for scope in slots[:3])
    initial = tuple(' '.join(t.text for t in drive.tokens[scope.start:scope.end+2]) for scope in slots[3:])
    spans = [(drive.tokens[s.start].line,drive.tokens[s.end].line) for s in slots]
    return stop, initial, spans, guard_cases(modules,texts,selected,drive,scopes)


def s32(value):
    return (value+0x80000000)%0x100000000-0x80000000


def half(value):
    return -(abs(value)//2) if value<0 else value//2


def model(states,values,deceleration,morph):
    states = list(states)
    values = list(values)
    trace = 1
    flag = 1
    for index,state in enumerate(states):
        if state==4:
            if index==2:
                trace = trace*16+3
            else:
                trace = trace*16+2
                flag = 0
                if morph:
                    states[1] = 3
        elif state in (1,2,3):
            if state==1:
                values[index] = half(s32(-values[index]))
            else:
                values[index] = half(deceleration[index] if state==3 else values[index])
            states[index] = 2
        else:
            states[index] = 0
    return [trace*16+4,flag, *states, *(value&0xffffffff for value in values)]


def fixture(stop,initial):
    count = 6+21+len(CASES)*len(TERMS)*8
    types = ['type', '  PBits = ^DWord;', '  tspeedRampData = record',
             *(f'    {names.replace(" ",",")}: {kind};' for names,kind in FIELD_SEQUENCE),'  end;']
    constants = [f'  {name} = {value};' for value,name in enumerate(STATE_NUMBERS)]
    preamble = [f'program {NAME};','const',*constants,
                '  cDirUp = 0; cDriveLEFT = %00000001; cDriveRIGTH = %00000010; cDriveLIFT = %00000100;',
                *types,'var','  srdL,srdR,srdLift : tspeedRampData;',
                f'  Results:array[0..{count}] of DWord;',
                '  Score:DWord; msTrackGoOn:Byte; MorphRight:Boolean;']
    procedures = ['''procedure Odometr_NVIC_IntDisabled();
begin Score := Score*16+1; end;
procedure Odometr_NVIC_IntEnable();
begin Score := Score*16+4; end;
procedure SetSpeedLR(var Left: tspeedRampData; SpeedLeft: Real; var Right: tspeedRampData; SpeedRight: Real);
begin
  if (SpeedLeft=0.0) and (SpeedRight=0.0) then Score:=Score*16+2;
  if MorphRight then Right.run_state:=crsRUN;
end;
procedure SetSpeedLift(Value:Real);
begin if Value=0.0 then Score:=Score*16+3; end;''',
        'procedure SetStop(); begin Odometr_NVIC_IntDisabled();',*stop,
        'Odometr_NVIC_IntEnable(); end;',
        'procedure DriveInit(); begin',*initial,'end;']
    body = ['begin']
    for index, owner in enumerate(OWNERS):
        body.extend(f'  {owner}.{field} := {value};' for field,value in
                    (('vdiv','255'),('direction','255'),('drive0','255'),('v0','3.0'),('v1','-4.0'),
                     ('run_state','165'),('accel_count',str(123+index))))
    body.append('  DriveInit();')
    expected = []
    def result(expression,value):
        body.append(f'  Results[{len(expected)}] := {expression};')
        expected.append(value)
    result('SizeOf(srdL)',84)
    for field, offset in (('run_state',1),('decel_count',28),('accel_count',32),('v0',52),('v1',56)):
        result(f'DWord(@srdL.{field}) - DWord(@srdL)',offset)
    for index, owner in enumerate(OWNERS):
        for field,value in (('vdiv',0),('direction',0),('drive0',1<<index)):
            result(f'{owner}.{field}',value)
        for field in ('v0','v1'):
            result(f'PBits(@{owner}.{field})^',0)
        result(f'{owner}.run_state',165)
        result(f'DWord({owner}.accel_count)',123+index)
    for left,right,lift,morph in CASES:
        for values,deceleration in TERMS:
            body.extend(('  Score := 0;', '  msTrackGoOn := 1;', f'  MorphRight := {str(morph).lower()};'))
            for owner,state,accel,decel in zip(OWNERS,(left,right,lift),values,deceleration):
                body.append(f'  {owner}.run_state := {state};')
                for field,value in (('accel_count',accel),('decel_count',decel)):
                    body.append(f'  {owner}.{field} := LongInt(0x{value&0xffffffff:08X});')
            body.append('  SetStop();')
            expressions = ['Score','msTrackGoOn',*(f'{owner}.run_state' for owner in OWNERS),
                           *(f'DWord({owner}.accel_count)' for owner in OWNERS)]
            for exp,value in zip(expressions,model((left,right,lift),values,deceleration,morph)):
                result(exp,value)
    assert len(expected)==count
    body.extend((f'  Results[{count}] := 0x{MARKER:08X};','  while true do;','end.',''))
    source = '\n'.join([*preamble,*procedures,*body])
    raw = WORK/'fixtures'/f'{NAME}.mpas'
    lowered = WORK/'lowered'/raw.name
    for path in (raw,lowered):
        path.parent.mkdir(parents=True,exist_ok=True)
    parsed = Module(tokens(source,raw),str(raw))
    changes = explicit_field_edits(parsed,verified_scopes(parsed))
    write_fixture(raw,source)
    write_fixture(lowered,apply(source,changes))
    assert not any(token.text.casefold()=='with' for token in tokens(read_source(lowered)[0],lowered))
    return raw,lowered,expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-only',action='store_true')
    parser.add_argument('--reuse',action='store_true')
    opts=parser.parse_args()
    snapshot=verify_snapshot(SNAPSHOT)
    stop,initial,spans,rejected=setup_source()
    raw,lowered,expected=fixture(stop,initial)
    with patch.object(native,'WORK',WORK/'native'):
        compiler=native.prepare_native(TARGET)
        out,built=native.build_native(compiler,TARGET,raw,[])
    observed=native_values(out,built,TARGET,compiler,NAME,len(expected),MARKER)
    assert observed == expected, [(i,a,b) for i,(a,b) in enumerate(zip(observed,expected)) if a!=b][:15]
    profiles={'mPARM':{'sha256':built['sha256'],'values':observed}}
    print('mPARM',len(observed),'values')
    if not opts.native_only:
        for profile in ('debug','release'):
            out=WORK/profile
            if not opts.reuse:
                built=apc.build(lowered,[],out,profile,target=TARGET.name)
                assert sha(out/f'{NAME}.bin')==built['sha256']
            values,_=execute_target(out,NAME,len(expected),MARKER,TARGET)
            assert values==observed, [(i,a,b) for i,(a,b) in enumerate(zip(values,observed)) if a!=b][:15]
            profiles[profile]={'sha256':sha(out/f'{NAME}.bin'),'values':values}
            print(profile,len(values),'values')
    assert snapshot==verify_snapshot(SNAPSHOT)
    (WORK/'results.json').write_text(json.dumps({'scopes':spans,'rejected':rejected,'profiles':profiles},indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
