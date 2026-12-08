"""Check duplicate public record names outside the root's type references."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import apc
from arm_emulator import execute_target
import compare_targets as native
from compat.corpus import verify_snapshot
from compat.frontend import CompatibilityError
from compat.rtl import sha
from compat.targets import get_target
from run_record_strings import native_values


ROOT=apc.ROOT
WORK=ROOT/'build/duplicate-record-scope'
TARGET=get_target('STM32F767ZI')
PROGRAM='RecordScopeProbe'
MARKER=0x600D0024
EXPECTED=[29,41,70]


def write(path, source):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(source.strip().replace('\n','\r\n').encode('ascii')+b'\r\n')
    return path


def inputs():
    root=WORK/'inputs'
    main=write(root/(PROGRAM+'.mpas'), f'''
program {PROGRAM};
var Results: array[0..3] of DWord;
begin
  Results[0]:=MeasureLeft();
  Results[1]:=MeasureRight();
  Results[2]:=MeasureBoth();
  Results[3]:={MARKER};
  while true do;
end.
''')
    units=[]
    for label,cosine,answer in (('Left','0.5',29),('Right','0.75',41)):
        units.append(write(root/(label+'Scope.mpas'), f'''
unit {label}Scope;
type TAngle = record CosAng, SinAng: Real; end;
function Measure{label}: Word;
implementation
function Measure{label}: Word;
var Point: TAngle;
begin
  Point.CosAng:={cosine};
  Point.SinAng:=0.25;
  if (Point.CosAng={cosine}) and (Point.SinAng=0.25) then Result:={answer}
  else Result:=0;
end;
end.
'''))
    units.append(write(root/'ReaderScope.mpas', '''
unit ReaderScope;
uses LeftScope, RightScope;
function MeasureBoth: Word;
implementation
function MeasureBoth: Word;
begin
  Result:=MeasureLeft()+MeasureRight();
end;
end.
'''))
    return main,units


def native_probe(main, units):
    native.WORK=WORK/'native'
    compiler=native.prepare_native(TARGET)
    device,folder,libraries=native.native_config(TARGET)
    out=native.WORK/'run'
    out.mkdir(exist_ok=True)
    selected=[main,*units]
    for path in selected:
        (out/path.name).write_bytes(path.read_bytes())
    project=write(out/(PROGRAM+'.mppar'),'\n'.join((
        '[DEVICE]',f'Name={device}','Clock=216000000','[FILES]',
        f'Count={len(selected)}',*(f'File{i}={path.name}' for i,path in enumerate(selected)))))
    cmd=[str(compiler/'mPARM.exe'),'-RA','-MSF','-DBG','-LHF','-BIN','-p'+device,'-fo216','-N'+str(project)]
    cmd+=['-SP'+str(p)+'\\' for p in (compiler/'Defs',compiler/'Uses'/folder,out)]+libraries
    cmd.extend(p.name for p in selected)
    result=subprocess.run(cmd,cwd=out,capture_output=True,timeout=60)
    log=(result.stdout+result.stderr).decode('cp1251',errors='replace').replace('\x00','')
    (out/'compiler.log').write_text(log,encoding='utf-8')
    assert result.returncode==0 and 'Project Linked Successfully' in log, log[-5000:]
    listing=out/(PROGRAM+'.lst')
    symbols=[{'address':int(address,16),'bytes':int(size),'name':name}
             for address,size,name in re.findall(r'^(0x[\dA-Fa-f]+)\s+\[(\d+)\]\s+(\S+)',
                                                 listing.read_text(encoding='cp1251'),re.M)]
    values=native_values(out,{'symbols':symbols},TARGET,compiler,PROGRAM,len(EXPECTED),MARKER)
    assert values==EXPECTED
    return {'values':values,'binSha256':sha(out/(PROGRAM+'.bin')),'listingSha256':sha(listing),
            'compilerSha256':sha(compiler/'mPARM.exe'),'projectSha256':sha(project)}


def project_attempt():
    snapshots=ROOT/'legacy-snapshots/autonomy-20261206'
    project=snapshots/'GOZ-G2T'/'G2T.mppar'
    bindings=json.loads((ROOT/'reports/include-dependencies.json').read_bytes())['bindings']
    includes=[ROOT/name for name in bindings['GOZ-G2T/G2T.mppar']]
    directories=[project.parent,snapshots/'GOZ-Shuttle',*includes]
    for folder in directories:
        verify_snapshot(folder)
    digest=sha(project)
    try:
        result=apc.build(project,[],WORK/'goz-g2t','release',include_dirs=includes)
    except CompatibilityError as error:
        assert error.code!='MP028' or 'tangle' not in str(error).lower(), error
        result={'status':'stopped','diagnostic':str(error).replace(str(project.parent),'$SNAPSHOT')}
    for folder in directories:
        verify_snapshot(folder)
    assert sha(project)==digest
    return {'projectSha256':digest,'status':result['status'],
            'diagnostic':result.get('diagnostic'),'snapshotsVerified':True}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-only',action='store_true')
    args=parser.parse_args()
    source,units=inputs()
    oracle=native_probe(source,units)
    print('mPARM',oracle,flush=True)
    if args.native_only:
        return
    report={'status':'passed','hardwareTested':False,'target':TARGET.name,'native':oracle,
            'sourceSha256':{path.name:sha(path) for path in [source,*units]},'arm':{},'negative':[]}
    for profile in ('debug','release'):
        out=WORK/profile
        result=apc.build(source,units,out,profile,target=TARGET.name,legacy_cli_scope=True)
        values,_=execute_target(out,PROGRAM,len(EXPECTED),MARKER,TARGET)
        assert values==EXPECTED and sha(out/(PROGRAM+'.bin'))==result['sha256']
        report['arm'][profile]={'values':values,'binSha256':result['sha256']}
    different=write(WORK/'inputs/DifferentScope.mpas',
                    'unit DifferentScope; type TAngle = record Raw: DWord; end; implementation end.')
    both=write(WORK/'inputs/BothScope.mpas',
               'unit BothScope; uses LeftScope, RightScope; var Ambiguous: TAngle; implementation end.')
    cases=(
        ('bare-record','var Angle: TAngle;',units),
        ('explicit-conflicting-uses','uses LeftScope, RightScope;',units),
        ('different-record-definitions','',[units[0],different]),
        ('conflicting-unit-uses','',[*units,both]),
    )
    for case,body,dependencies in cases:
        bad=write(WORK/'inputs'/(case+'.mpas'),f'program Rejected; {body} begin end.')
        try:
            apc.build(bad,dependencies,WORK/'negative'/case,'release',target=TARGET.name,legacy_cli_scope=True)
        except CompatibilityError as error:
            assert error.code=='MP028', error
            report['negative'].append({'case':case,'message':str(error)})
        else:
            raise AssertionError(case)
    report['gozG2t']=project_attempt()
    print('GOZ-G2T',report['gozG2t'],flush=True)
    (ROOT/'reports/duplicate-record-scope-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
