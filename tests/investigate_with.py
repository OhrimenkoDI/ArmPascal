"""Observe WITH evaluation and verify MP021 without deploying a guard bypass.

Only this research process bypasses the production guard, restored in finally.
An explicit fixture-specific port demonstrates the compatible field accesses.
"""
import json
from pathlib import Path
import compare_targets as native
from run_record_layout import observe
from run_record_strings import native_values
from compat.targets import TARGETS
from emulator_version import engine_info
from compat.frontend import CompatibilityError
import compat.with_scopes as with_scopes
import apc

ROOT=native.ROOT
WORK=ROOT/'build/with-investigation'
EXPECTED=[1,11,20,3,4,77,88,31,32,3,4,7,9,77,88,31,41,51,53,52]
NATIVE_EXPECTED=[1,11,20,3,4,77,88,31,20,3,32,7,9,77,88,31,41,51,53,52]
MARKER=0x600D0058


def main():
    source=ROOT/'tests/fixtures/WithScalarProbe.mpas'
    text=source.read_text(encoding='ascii')
    pointer_body='''  with ChosenCell^ do begin
    ShadowValue:=31;ChosenCell:=@ProbeCells[1];ShadowCount:=32;
  end;'''
    assert pointer_body in text
    port=WORK/'inputs/WithExplicitPort.mpas';port.parent.mkdir(parents=True,exist_ok=True)
    port_text=text.replace('program WithScalarProbe;', 'program WithExplicitPort;').replace(pointer_body,
        '  ChosenCell^.ShadowValue:=31;ChosenCell:=@ProbeCells[1];ChosenCell^.ShadowCount:=32;')
    port.write_bytes(port_text.replace('\n','\r\n').encode('ascii'))
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
        'scope':'Pointer WITH follows rebinding in mikroPascal but captures initial record in FPC. Production MP021 rejection; private in-process bypass demonstrates the mismatch. Fixture-specific explicit field port agrees. Arrays, shadowing, control flow and nested scalar scopes also observed. Not general string-record WITH support.',
        'sourceHashes':{str(p.relative_to(ROOT)):native.sizes.sha(p) for p in
            [Path(__file__),source,ROOT/'compat/with_scopes.py',ROOT/'compat/pointers.py',ROOT/'tests/run_record_layout.py',ROOT/'tests/run_record_strings.py']},
        'fpcSha256':native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
        'explicitPortSha256':native.sizes.sha(port),
        'expectedFpc':EXPECTED,'expectedNative':NATIVE_EXPECTED,'targets':{}}
    original=with_scopes.guard_pointer_with
    try:
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target)
            out,built=native.build_native(compiler,target,source,[])
            values=native_values(out,built,target,compiler,source.stem,len(EXPECTED),MARKER)
            row=report['targets'][target.name]={'native':{'values':values,'binSha256':built['sha256'],
                'flashBytes':built['flashBinBytes'],'staticRamBytes':built['staticRamBytes'],'inputs':built['inputHashes']},'profiles':{}}
            assert values==NATIVE_EXPECTED,(target.name,'native',values)
            for profile in ['debug','release']:
                out=WORK/target.name/profile/'research-only'
                try:
                    with_scopes.guard_pointer_with=lambda *args:None
                    built=apc.build(source,[],out,profile,target=target.name)
                finally:with_scopes.guard_pointer_with=original
                values,stats=observe(out,source.stem,len(EXPECTED),MARKER,target)
                assert values==EXPECTED,(target.name,profile,values)
                item=row['profiles'][profile]={'researchOnlyValues':values,'execution':stats,'flashBytes':built['flashBytes'],
                    'staticRamBytes':built['staticRamBytes'],'binSha256':built['sha256']}
                safe_out=WORK/target.name/profile/'explicit-port'
                safe=apc.build(port,[],safe_out,profile,target=target.name)
                safe_values,safe_stats=observe(safe_out,port.stem,len(EXPECTED),MARKER,target)
                assert safe_values==NATIVE_EXPECTED,(target.name,profile,safe_values)
                item['explicitPort']={'values':safe_values,'execution':safe_stats,'flashBytes':safe['flashBytes'],
                    'staticRamBytes':safe['staticRamBytes'],'binSha256':safe['sha256']}
                assert (safe_out/'build-result.json').exists()
                try:apc.build(source,[],safe_out,profile,target=target.name)
                except CompatibilityError as exc:
                    assert exc.code=='MP021' and exc.line==25,(exc.code,exc.line)
                    assert not (safe_out/'build-result.json').exists()
                    item['productionRejection']={'code':exc.code,'line':exc.line,'staleMarkerRemoved':True}
                else:raise AssertionError('Incompatible pointer WITH accepted')
            print(target.name,'20 WITH observations checked; pointer rebinding differs',flush=True)
        # Grammar differences are separate from the pointer evaluation defect.
        native.WORK=WORK/'native-grammar';target=TARGETS['STM32G030F6']
        compiler=native.prepare_native(target);report['grammar']={}
        for name,body,diagnostic in [
            ('WithImplicitProbe',text.replace('WithScalarProbe','WithImplicitProbe').replace('with ChosenCell^ do','with ChosenCell do'),
             'With statment cannot be used with this argument "pointer"'),
            ('WithCommaProbe',port_text.replace('WithExplicitPort','WithCommaProbe').replace('with ProbeCells[1] do begin ShadowValue:=41','with ProbeCells[0],ProbeCells[1] do begin ShadowValue:=41'),
             'Expected "do" but "," found')]:
            probe=WORK/'inputs'/(name+'.mpas');probe.write_bytes(body.replace('\n','\r\n').encode('ascii'))
            case=report['grammar'][name]={'sourceSha256':native.sizes.sha(probe)}
            try:native.build_native(compiler,target,probe,[])
            except RuntimeError as exc:
                assert diagnostic in str(exc),str(exc)
                case['nativeRejection']=str(exc)[-1800:]
            else:raise AssertionError('Unexpected native syntax acceptance: '+name)
            out=WORK/'grammar'/name
            if name=='WithImplicitProbe':
                try:apc.build(probe,[],out,'release')
                except RuntimeError as exc:
                    assert 'Expression type must be class or record type' in str(exc)
                    case['fpcRejection']=str(exc)
                else:raise AssertionError('Implicit WITH pointer unexpectedly accepted')
            else:
                built=apc.build(probe,[],out,'release')
                values,_=observe(out,probe.stem,len(EXPECTED),MARKER,target)
                assert values==NATIVE_EXPECTED
                case['fpcExtension']={'values':values,'binSha256':built['sha256']}
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:
        with_scopes.guard_pointer_with=original
        (ROOT/'reports/with-investigation.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':main()
