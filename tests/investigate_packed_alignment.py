"""Reproduce unsafe ordinary VAR binding; verify the production MP020 guard.

Only this test process temporarily bypasses the adapter check to demonstrate
the underlying FPC code. No compiler/runtime source is patched or deployed.
"""
import json
from pathlib import Path
import compare_targets as native
from run_record_layout import observe
from compat.targets import TARGETS
from compat.frontend import CompatibilityError
import compat.packed as packed
from emulator_version import engine_info
import apc

ROOT=native.ROOT
WORK=ROOT/'build/packed-alignment-investigation'


def main():
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
        'fpcSha256':native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
        'guardSha256':native.sizes.sha(ROOT/'compat/packed.py'),
        'scriptSha256':native.sizes.sha(Path(__file__)),
        'scope':'Ordinary scalar/record VAR loses packed alignment. Production rejects MP020. Private in-process guard bypass demonstrates ARMv6-M unaligned stores; never flashed.',
        'cases':{}}
    original=packed.guard_packed_arguments
    try:
        WORK.mkdir(parents=True,exist_ok=True)
        for name,body in [('Scalar','procedure SetValue(var V:dword);begin V:=0x12345678;end;\nbegin SetValue(Outer.Value.D);'),
                          ('Record','procedure SetValue(var V:TInner);begin V.D:=0x12345678;end;\nbegin SetValue(Outer.Value);')]:
            source=WORK/(name+'VarProbe.mpas')
            source.write_bytes(('program '+source.stem+';\ntype TInner=record B:byte;D:dword;end;TOuter=packed record Prefix:byte;Value:TInner;end;\nvar Results:array[0..1]of dword;Outer:TOuter;\n'+body+'\nResults[0]:=Outer.Value.D;Results[1]:=0x600D0053;while True do;end.\n').replace('\n','\r\n').encode())
            row={'sourceSha256':native.sizes.sha(source),'profiles':{}};report['cases'][name]=row
            for profile in ['debug','release']:
                out=WORK/name/profile/'production'
                try:apc.build(source,[],out,profile,target='STM32G030F6')
                except CompatibilityError as exc:
                    assert exc.code=='MP020',str(exc)
                    item={'productionDiagnostic':str(exc)}
                else:raise AssertionError('Unsafe production VAR binding was accepted')
                private=WORK/name/profile/'unsafe-research-only'
                try:
                    packed.guard_packed_arguments=lambda *args,**kwargs:None
                    built=apc.build(source,[],private,profile,target='STM32G030F6')
                finally:packed.guard_packed_arguments=original
                try:observe(private,source.stem,1,0x600D0053,TARGETS['STM32G030F6'])
                except AssertionError as exc:
                    assert exc.args and exc.args[0][0]=='ARMv6-M unaligned RAM access',str(exc)
                    item['unsafeAccess']=exc.args[0][1]
                    assert item['unsafeAccess']['bytes']==4 and item['unsafeAccess']['access']=='write4'
                else:raise AssertionError('Expected underlying unsafe FPC VAR store not reproduced')
                item['unsafeBinSha256']=built['sha256'];row['profiles'][profile]=item
            print(name,'MP020 confirmed; underlying FPC unaligned store reproduced in D/R',flush=True)
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:
        packed.guard_packed_arguments=original
        (ROOT/'reports/packed-alignment-investigation.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
