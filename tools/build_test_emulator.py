"""Build the pinned ARM-only Unicorn engine; never change global Python packages."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
REVISION = '2bf1098e0defd95dd28553e78f853412e0507958'


def main():
    if sys.platform != 'win32':
        raise SystemExit('This reproducible build recipe currently supports Windows/MSVC only')
    src = ROOT/'tmp/unicorn-src'
    build = ROOT/'tmp/unicorn-build'
    deps = ROOT/'tmp/testdeps/unicorn'
    if not (deps/'lib/unicorn.dll').exists():
        raise SystemExit('First install requirements-test.txt into tmp/testdeps')
    def run(*args, cwd=ROOT):
        return subprocess.check_output([str(x) for x in args],cwd=cwd,stderr=subprocess.STDOUT,text=True)
    if not src.exists():
        print(run('git','clone','--filter=blob:none','--no-checkout',
                  'https://github.com/unicorn-engine/unicorn.git',src))
    if run('git','status','--porcelain',cwd=src).strip():
        raise SystemExit('Refusing to overwrite modified Unicorn sources')
    run('git','checkout','--detach',REVISION,cwd=src)
    assert run('git','rev-parse','HEAD',cwd=src).strip()==REVISION
    vswhere=Path(r'C:\Program Files (x86)\Microsoft Visual Studio\Installer\vswhere.exe')
    instance=run(vswhere,'-latest','-products','*','-version','[17.0,18.0)',
                 '-requires','Microsoft.VisualStudio.Component.VC.Tools.x86.x64',
                 '-property','installationPath').strip()
    if not instance:raise SystemExit('Visual Studio 2022 C++ Build Tools required')
    print(run('cmake','-S',src,'-B',build,'-G','Visual Studio 17 2022','-A','x64',
              '-DCMAKE_GENERATOR_INSTANCE='+instance,'-DUNICORN_ARCH=arm',
              '-DUNICORN_BUILD_TESTS=ON','-DUNICORN_LEGACY_STATIC_ARCHIVE=OFF'))
    print(run('cmake','--build',build,'--config','Release','--parallel','4'))
    tests=run(build/'Release/test_arm.exe')
    print(tests)
    if 'SUCCESS: All unit tests have passed.' not in tests:
        raise SystemExit('Upstream ARM tests did not pass')
    dll=build/'Release/unicorn.dll'
    digest=hashlib.sha256(dll.read_bytes()).hexdigest()
    shutil.copy2(dll,deps/'lib/unicorn.dll')
    manifest={'upstreamRevision':REVISION,'dllSha256':digest,'architectures':['arm'],
              'reason':'Unicorn #2309: memory hooks corrupt Thumb IT state in released 2.1.4',
              'upstreamArmTests':'passed','upstreamArmTestCount':tests.count('[ OK ]')}
    (deps/'arm-pascal-engine.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print('Installed isolated corrected test engine:',digest)


if __name__=='__main__':main()
