"""Build a private ARM FPC control and the optional D193 spill-slot candidate."""
from pathlib import Path
import sys, subprocess, json, shutil, tempfile
import os
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'fpc-arm'))
import build_embedded_eabi as builder
WORK=ROOT/'build/spill-1132'
REV='9c056f4093b396dcc0fd70caaa12fbda6554861d'


def export(dest,exe):
    builder.export(ROOT,REV,['apc.py','compat','upstream.lock.json','vscode-arm-pascal/backend','fpc-arm/board',
        'tests/compare_targets.py','tests/compare_speed.py','tests/compare_sizes.py','tests/run_strings.py',
        'tests/emulator_version.py','tests/run_record_strings.py','tests/arm_emulator.py',
        'tests/run_callback_groups.py','tests/run_shadowed_callbacks.py','tests/run_long_shadow.py'],dest)
    source=dest/'fpc-arm/source'
    commit=json.loads((dest/'upstream.lock.json').read_bytes())['fpc']['commit']
    builder.export(ROOT/'fpc-arm/source',commit,['rtl/inc','rtl/arm','rtl/embedded','rtl/objpas/objpas.pp'],source)
    shutil.copytree(ROOT/'tmp/testdeps/unicorn',dest/'tmp/testdeps/unicorn',ignore=shutil.ignore_patterns('__pycache__'))
    (source/'compiler').mkdir()
    shutil.copyfile(exe,source/'compiler/ppcrossarm.exe')


def compile_pair(root):
    builder.OUT = root
    control = builder.build(ROOT/'fpc-arm/source',ROOT/'fpc-arm/bootstrap/ppc386.exe',None)
    base = control.parent.parent/'source'
    trial = root/'patched'
    trial.mkdir()
    builder.prepare(trial, ROOT/'fpc-arm/source')
    source = trial/'source'
    unit = source/'compiler/rgobj.pas'
    unit.write_bytes(unit.read_bytes().replace(b'\r\n',b'\n'))
    patch = ROOT/'fpc-arm/embedded-spill-slots.patch'
    env = dict(os.environ, GIT_CEILING_DIRECTORIES=str(trial))
    for options in (['--check'],[]):
        subprocess.run(['git','apply','--no-index',*options,'-'],input=patch.read_bytes().replace(b'\r\n',b'\n'),
                       check=True,cwd=source,env=env)
    compiler = source/'compiler'
    units = trial/'units'
    units.mkdir()
    with (trial/'cross.log').open('wb') as log:
        subprocess.run([base/'compiler/ppc.exe','-O2','-n','-Fuarm','-Fusystems',
                        '-Fu'+str(base/'rtl/units/i386-win32'),'-Fiarm','-FE.','-FU'+str(units),
                        '-dRELEASE','-darm','-dGDB','-dBROWSERLOG','-oppcrossarm.exe','pp.pas'],
                       cwd=compiler,check=True,stdout=log,stderr=subprocess.STDOUT)
    return control, compiler/'ppcrossarm.exe'


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    WORK.mkdir(exist_ok=True,parents=True)
    root = Path(tempfile.mkdtemp(prefix='r-',dir=WORK))
    print(root,flush=True)
    evidence = dict(exportRevision=REV, compilerBase=builder.REVISION, hardwareTested=False,
                    patch=builder.sha(ROOT/'fpc-arm/embedded-spill-slots.patch'))
    for stage, exe in zip(('control','trial'),compile_pair(root)):
        dest = root/stage
        export(dest,exe)
        with (root/(stage+'.log')).open('wb') as log:
            subprocess.run([sys.executable,'-u','-B',ROOT/'tests/spill_slot_probe.py'],cwd=dest,
                           stdout=log,stderr=subprocess.STDOUT,check=True)
        result = json.loads((dest/'build/test/results.json').read_bytes())
        assert len(result)==4
        for tests in result.values():
            assert all(row['compiler']==builder.sha(exe) for row in tests.values())
        evidence[stage]=result
    for cpu, cases in evidence['control'].items():
        trial=evidence['trial'][cpu]
        assert cases.keys()==trial.keys()
        for name, old in cases.items():
            current=trial[name]
            assert current['checks']==old['checks']
            if name in ('debug','branches-debug','opt3','no-regvar'):
                assert current['sha256']==old['sha256'], (cpu,name)
            if name=='release':
                assert current['frame'] < old['frame']
                assert current['observedStackBytes'] < old['observedStackBytes']
                assert current['entries']==old['entries']==515
            if name.startswith('branches-'):
                assert current['source']==old['source']
    (root/'verified.json').write_bytes((json.dumps(evidence,indent=2)+'\n').encode())
    print('Verified',root)


if __name__ == '__main__':
    main()
