"""Execute bounded variable concatenation and fail-before-write protections."""
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tmp/testdeps'))
import apc
from arm_emulator import execute_target
from emulator_version import engine_info
from compat.targets import TARGETS
from compare_sizes import sha
from record_variable_concat_oracle import EXPECTED,COUNT,MARKER
from run_strings import execute
from compat.frontend import translate,CompatibilityError


def main():
    source=ROOT/'tests/fixtures/VariableConcatProbe.mpas'
    oracle=json.loads((ROOT/'reports/variable-concat-oracle.json').read_text())
    assert oracle['status']=='passed native observation' and oracle['probeSha256']==sha(source)
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'probeSha256':sha(source),'oracleSha256':sha(ROOT/'reports/variable-concat-oracle.json'),
            'targets':{},'boundaryFailures':{},
            'scope':'2..16 simple parts; fixed input capacities 1..255; result at most 255; temporary stack buffer, no heap'}
    try:
        try:translate((ROOT/'tests/fixtures/AliasedConcatProbe.mpas').read_text(encoding='ascii'))
        except CompatibilityError as exc:
            assert exc.code=='MP016' and 'unsized native inputs are unsafe' in exc.message
            report['nativeUnsafeUnsizedInputs']='rejected before FPC, MP016'
        else:raise AssertionError('Native unsafe unsized concatenation was not rejected')
        for target in TARGETS.values():
            assert oracle['targets'][target.name]['values']==EXPECTED
            for profile in ['debug','release']:
                out=ROOT/'build/variable-concat-tests'/target.name/profile
                built=apc.build(source,[],out,profile,target=target.name)
                actual,stats=execute_target(out,source.stem,COUNT,MARKER,target)
                assert actual==EXPECTED,(target.name,profile,actual,EXPECTED)
                assert stats['observedStackBytes']<=1024,stats
                report['targets'][target.name+'-'+profile]={'values':actual,'binSha256':built['sha256'],
                    'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'execution':stats}
                print(target.name,profile,len(actual),'native variable-concat matches; stack',stats['observedStackBytes'],flush=True)
        for profile in ['debug','release']:
            for label,capacity,body in [
                ('destination_overflow',2,"InputText:='AB'; Dest:=InputText+InputText;"),
                ('unterminated_source',8,'for i:=0 to 8 do InputText[i]:=65; Dest:=InputText+InputText;'),
                ('result_over_255',300,"for i:=0 to 127 do LongText[i]:=65; LongText[128]:=0; Dest:=LongText+LongText;")]:
                text=('program ConcatBoundsProbe; var Results:array[0..1]of dword; Dest:string['+str(capacity)+']; '
                      'InputText:string[8]; LongText:string[128]; i:word; begin '
                      'Dest[0]:=88;Dest[1]:=89;Dest[2]:=90; Results[0]:=123; '+body+
                      ' Results[1]:=0x600D0035; while True do; end.\r\n')
                bad=ROOT/'build/variable-concat-bounds-input'/label/'ConcatBoundsProbe.mpas'
                bad.parent.mkdir(parents=True,exist_ok=True);bad.write_bytes(text.encode('ascii'))
                out=ROOT/'build/variable-concat-bounds'/label/profile
                apc.build(bad,[],out,profile)
                values,cpu,symbols=execute(out,'ConcatBoundsProbe',1,0x600D0035,expect_halt=True)
                assert values==[123]
                address=next(v for k,v in symbols.items() if k.endswith('_$$_DEST'))
                assert bytes(cpu.mem_read(address,3))==b'XYZ','Failure modified destination'
                report['boundaryFailures'][label+'-'+profile]='Halt(201), destination preserved'
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/variable-concat-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
