"""Measure all documented MikroE optimization levels, with and without SSA."""
import hashlib
import json
from pathlib import Path
import random
import struct
import subprocess

import compare_targets as native
import compare_speed as speed
from compat.targets import get_target
from emulator_version import engine_info

ROOT=native.ROOT
WORK=ROOT/'build/native-optimization'


def main():
    source=ROOT/'tests/fixtures/SpeedProbe.mpas';unit=ROOT/'tests/fixtures/legacy/uCRC32.mpas'
    baseline=json.loads((ROOT/'reports/target-comparison.json').read_text())
    assert baseline['status']=='passed'
    assert baseline['sourceSha256']==native.sizes.sha(source)
    assert baseline['unitSha256']==native.sizes.sha(unit)
    assert baseline['fpcSha256']==native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')
    rng=random.Random(20261206)
    datasets=[('zero',bytes(256),[0]*256),('ones',bytes([255])*256,[0xffffffff]*256),
              ('mixed',bytes(range(256)),[rng.getrandbits(32) for _ in range(256)])]
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'metric':'executed instructions and data accesses; not hardware time/cycles',
            'sourceCommit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
            'sourceSha256':native.sizes.sha(source),'unitSha256':native.sizes.sha(unit),
            'baselineReportSha256':native.sizes.sha(ROOT/'reports/target-comparison.json'),
            'optionsSource':'installed mikroPascal_PRO_ARM.chm: command_line.htm; -O final digit 0..5 and -SSA',
            'optionsPolicy':'-O1111111N preserves all listing/debug output switches; N varies 0..5',
            'targets':{},'failedConfigurations':[]}
    try:
        for target_name in ['STM32G030F6','STM32F401CC','STM32F767ZI','STM32H743VI']:
            target=get_target(target_name)
            native.WORK=WORK;compiler=native.prepare_native(target)
            row={'nativeProfiles':{},'armPascalRelease':baseline['targets'][target_name]['builds']['release']}
            report['targets'][target_name]=row
            # Re-execute the exact measured ARM Pascal image, without rebuilding it.
            fpc=row['armPascalRelease'];out=ROOT/'build/target-comparison'/target_name/'release'
            assert native.sizes.sha(out/'SpeedProbe.bin')==fpc['sha256']
            for label,data,words in datasets:
                result=speed.measure(out,{'symbols':[]},False,data,words,machine=native.machine(target))
                assert result==fpc['datasets'][label],(target_name,label,'FPC baseline changed')
            row['armPascalBaselineReexecuted']=True
            for ssa in [False,True]:
                for level in range(6):
                    key=f'O{level}'+('-SSA' if ssa else '')
                    options=[f'-O1111111{level}']+(['-SSA'] if ssa else [])
                    native.WORK=WORK/'variants'/key
                    try:
                        out,built=native.build_native(compiler,target,source,[unit],options=options)
                        item={k:v for k,v in built.items() if k!='symbols'}
                        item['datasets']={};item['status']='passed'
                        for label,data,words in datasets:
                            item['datasets'][label]=speed.measure(out,built,True,data,words,machine=native.machine(target,compiler))
                        row['nativeProfiles'][key]=item
                        print(target_name,key,built['flashBinBytes'],
                              {k:c['instructions'] for k,c in item['datasets']['mixed']['counters'].items()},flush=True)
                    except (AssertionError,RuntimeError,ValueError,OSError) as exc:
                        row['nativeProfiles'][key]={'status':'failed','options':options,'error':str(exc)}
                        report['failedConfigurations'].append({'target':target_name,'profile':key,'error':str(exc)})
                        print('NATIVE VARIANT FAILED',target_name,key,str(exc)[-500:],flush=True)
                    (ROOT/'reports/native-optimization.json').write_text(json.dumps(report,indent=2)+'\n')
            passed={k:v for k,v in row['nativeProfiles'].items() if v['status']=='passed'}
            assert passed,'No native configuration executed successfully'
            row['bestByMetric']={}
            for metric in ['flashBinBytes','crcKernel','hexKernel']:
                def value(item):
                    return item['flashBinBytes'] if metric=='flashBinBytes' else item['datasets']['mixed']['counters'][metric]['instructions']
                minimum=min(value(v) for v in passed.values())
                row['bestByMetric'][metric]={'value':minimum,'profiles':[k for k,v in passed.items() if value(v)==minimum]}
        report['status']='passed' if not report['failedConfigurations'] else 'completed with failed native configurations'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/native-optimization.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
