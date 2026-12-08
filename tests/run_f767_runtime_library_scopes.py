"""Verify SysTick reads outside actual Pascal LABEL and WITH statements."""

import json
from pathlib import Path
from unittest.mock import patch

import apc
import compare_targets as native
from compat import armbuild
from compat.targets import get_target
from run_record_strings import native_values
from run_systick import MARKER, VAL, observe, write
from test_runtime_library_scopes import LIBRARY, TARGET as TARGET_NAME


WORK = apc.ROOT / 'build/f767-runtime-library-scopes'
TARGET = get_target(TARGET_NAME)
COUNT = 3
SOURCE = f'''program SysTickProbe;
type TState=record Primary,Secondary:DWord; end;
var RecordState:TState;
    Results:array[0..{COUNT}] of DWord;
    ModeValue,InputValue:DWord;
procedure RunProbe;
label Finished;
begin
  Results[0]:=STK_VAL;
  with RecordState do begin
    Primary:=InputValue;
    case ModeValue of
      0: begin Secondary:=42; end;
      1: Secondary:=77;
    end;
  end;
  goto Finished;
  Results[1]:=255;
Finished:
  Results[1]:=RecordState.Primary+RecordState.Secondary;
  Results[2]:=STK_VAL;
  Results[{COUNT}]:=${MARKER:08X};
end;
begin
  RunProbe;
  while true do;
end.
'''


def run_native(entry):
    with patch.object(native,'WORK',WORK/'native'):
        compiler = native.prepare_native(TARGET)
        out,built = native.build_native(compiler,TARGET,entry,[])
    values = native_values(out,built,TARGET,compiler,entry.stem,COUNT,MARKER)
    assert values==[0,42,0],values
    return {'values':values,'binSha256':built['sha256']}


def build_fixture(entry,out,profile):
    build = armbuild.build

    def enable_goto(cfg,build_profile,backend):
        checked = backend.checked

        def checked_with_goto(args,*rest,**kwargs):
            if Path(args[0]).stem.lower()=='ppcrossarm':
                args = [args[0],'-Sg',*args[1:]]
            return checked(args,*rest,**kwargs)

        with patch.object(backend,'checked',checked_with_goto):
            return build(cfg,build_profile,backend)

    with patch.object(armbuild,'build',enable_goto):
        return apc.build(entry,[],out,profile,target=TARGET.name,libraries=(LIBRARY,))


def main():
    entry = write(WORK/'inputs/SysTickProbe.mpas',SOURCE)
    report = {'target':TARGET.name,'hardwareTested':False,'mPARM':run_native(entry),
              'armFixtureCompilerFlag':'-Sg','profiles':{}}
    for profile in ('debug','release'):
        out = WORK/profile
        built = build_fixture(entry,out,profile)
        scenarios = []
        for mode,argument,current in ((0,3,0),(0,17,0x123456),(1,23,0xFFFFFF)):
            def oracle(_mode,_initial):
                return [current,(42 if mode==0 else 77)+argument,current],[('read',VAL,4,current)]*2
            scenarios.append(observe(out,TARGET,mode,0,argument,oracle=oracle,read_count=COUNT,initial_current=current))
        report['profiles'][profile] = {'binSha256':built['sha256'],'scenarios':scenarios}
    (apc.ROOT/'reports/f767-runtime-library-scopes-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
