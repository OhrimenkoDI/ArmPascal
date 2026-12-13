"""Rebuild a pinned arm-embedded compiler, RTL and G030 program from Git objects."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from check_mparm_g030_relocation import ROOT, digest, environment, export


REV = '1d91f1bb10cc2808c30bcb95d7eb3653a88bc779'
COMPILER = '3666725af259350502402efe9e18b990cd1a30b44a54df13a7eedf299a58ab79'


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--thumb-bare-args',action='store_true')
    bare = parser.parse_args().thumb_bare_args
    revision = '228bf6eda4375511ac28d53416aff5152e290b4b' if bare else REV
    compiler = 'f3cdff2cdf5744ab82022854e3653007c9f90e897b76f553a069f54be9014ccf' if bare else COMPILER
    extra = ['fpc-arm/embedded-thumb-bare-args.patch','fpc-arm/embedded-thumb-sp-width.patch'] if bare else []
    parent = ROOT/('build/clean-1511' if bare else 'build/clean-1451')
    parent.mkdir(parents=True,exist_ok=True)
    job = Path(tempfile.mkdtemp(prefix='kit-',dir=parent))
    print(job,flush=True)
    src = job/'src'
    export(ROOT,revision,src,[*extra,'upstream.lock.json','apc.py','compat','vscode-arm-pascal/backend',
                         'fpc-arm/board','fpc-arm/build_embedded_eabi.py','fpc-arm/build_embedded_rtl.py',
                         'fpc-arm/embedded-thumb-frame.patch','fpc-arm/embedded-objcopy-paths.patch',
                         'tests/check_g030_eabi_cli.py','tests/check_g030_cli.py','tests/arm_emulator.py',
                         'tests/check_abi_rtl.py','tests/emulator_version.py'])
    pinned = json.loads((src/'upstream.lock.json').read_bytes())['fpc']['commit']
    export(ROOT/'fpc-arm/source',pinned,src/'fpc-arm/source',
           ['rtl/inc','rtl/arm','rtl/embedded','rtl/objpas/objpas.pp'])
    # Only the bootstrap, external GNU tools and the emulator come from the host.
    bootstrap = ROOT/'fpc-arm/bootstrap/ppc386.exe'
    shutil.copytree(ROOT/'tmp/testdeps/unicorn',src/'tmp/testdeps/unicorn',
                    ignore=shutil.ignore_patterns('__pycache__'))
    env = environment(src)
    # Git discovers the parent project below build/. Keep only the alternate
    # object store. GIT_WORK_TREE would make git apply filter out FPC paths.
    objects = Path(env['GIT_DIR'])/'objects'
    del env['GIT_DIR'], env['GIT_WORK_TREE']
    env['GIT_ALTERNATE_OBJECT_DIRECTORIES'] += os.pathsep+str(objects)
    for repo in (src, src/'fpc-arm/source'):
        subprocess.run(['git','init','-q',repo],check=True)

    def invoke(tag, *args):
        p = subprocess.run([sys.executable,'-I','-S','-B',*args],cwd=src,env=env,
                           capture_output=True,text=True,timeout=420)
        (job/(tag+'.txt')).write_text(p.stdout+p.stderr,encoding='utf-8')
        assert not p.returncode, (tag,(p.stdout+p.stderr)[-1200:])
        return p.stdout.strip()

    builder = 'fpc-arm/build_embedded_eabi.py'
    flags = ['--thumb-bare-args'] if bare else []
    raw = invoke('compiler',builder,'--objcopy-paths',*flags,'--source-repo',src/'fpc-arm/source','--bootstrap',bootstrap)
    exe = Path(raw)
    assert exe.is_relative_to(src/'build') and digest(exe)==compiler
    print(exe,flush=True)
    meta = json.loads(exe.with_name('build.json').read_bytes())
    assert meta['builderSha256']==digest(src/builder) and len(meta['patchSha256'])==4+len(extra)
    assert meta.get('thumbBareArgs',False) is bare and meta['objcopyPaths'] is True
    for name in extra:
        assert meta['patchSha256'][name]==digest(src/name)
    # Isolated Python deliberately omits the script directory.
    run = "import sys,runpy;sys.path[:0]=['tests','.'];sys.argv=sys.argv[1:];runpy.run_path(sys.argv[0],run_name='__main__')"
    text = invoke('probe','-c',run,'tests/check_g030_eabi_cli.py','--compiler',exe)
    folder = Path(text.splitlines()[0])
    assert folder.is_relative_to(src/'build')
    data = json.loads((folder/'verified.json').read_bytes())
    assert data['compiler']==compiler and len(data['errors'])==6
    refs = json.loads((ROOT/'reports/g030-eabi-cli-20261213.json').read_bytes())
    for name in ('debug','release','repeat'):
        assert data['cases'][name]['sha256']==refs['cases'][name]['sha256']
    result = dict(revision=revision,hardwareTested=False,compiler=meta,probe=data)
    (job/'verified.json').write_bytes((json.dumps(result,indent=2)+'\n').encode())
    print('verified',job)


if __name__ == '__main__':
    main()
