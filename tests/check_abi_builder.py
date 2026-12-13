"""Verify the standalone builder separately from its dependency-free build path."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import check_abi_rebuild as replay
from check_abi_standalone import configure, literal_probe


ROOT = replay.root
REVISION = '2b91202ed863bced5791aae4d53d1f4abfdace93'
BUILDER = ROOT/'fpc-arm/build_embedded_eabi.py'
OUT = ROOT/'build/abi-stage-1122'


def invoke(*args):
    # Isolated Python without site-packages, test imports or user environment hooks.
    return subprocess.run([sys.executable,'-I','-S','-B',BUILDER,*args],cwd=ROOT,
                          capture_output=True,text=True,timeout=600)


def bad_inputs():
    failed = []
    for option,path,reason in (
        ('--bootstrap',ROOT/'upstream.lock.json','Unexpected bootstrap SHA-256'),
        ('--make-bin',ROOT/'docs','Missing'),
        ('--source-repo',ROOT,'archive'),
    ):
        before = set(OUT.glob('compiler-*/bin/ppcrossarm.exe'))
        process = invoke(option,path)
        assert process.returncode==1 and not process.stdout
        assert 'Build failed:' in process.stderr and reason in process.stderr, process.stderr
        assert set(OUT.glob('compiler-*/bin/ppcrossarm.exe'))==before
        failed.append(dict(argument=option,invalidInput=path.relative_to(ROOT).as_posix(),exit=1,
                           diagnostic=reason,published=False))
    return failed


def verify(artifact):
    artifact = artifact.resolve()
    assert artifact.is_relative_to(OUT) and artifact.name=='ppcrossarm.exe'
    meta = json.loads(artifact.with_name('build.json').read_bytes())
    assert meta['builderSha256']==replay.sha(BUILDER)
    assert meta['projectCommit']==REVISION and meta['compilerSha256']==replay.sha(artifact)
    build = artifact.parent.parent
    assert not (build/'tests').exists() and not (build/'tmp/testdeps').exists()
    assert not (build/'fpc-arm/patch_embedded_eabi.py').exists()
    configure(Path(tempfile.mkdtemp(prefix='verify-',dir=OUT)))
    replay.export(ROOT,replay.dest,REVISION,[
        'apc.py','compat','upstream.lock.json','vscode-arm-pascal/backend',
        'tests/compare_targets.py','tests/compare_speed.py','tests/compare_sizes.py','tests/run_strings.py',
        'tests/emulator_version.py','tests/check_abi_record_spill.py','tests/check_abi_gcc_calls.py',
        'reports/abi-standalone-20261213.json'])
    prior = json.loads((replay.dest/'reports/abi-standalone-20261213.json').read_bytes())
    assert meta['sourceCommit']==prior['upstream']
    assert meta['bootstrapSha256']==prior['bootstrapSha256']
    expected = {'fpc-arm/fpc-3.2.2-g030.patch':prior['basePatchSha256'],
                                 'fpc-arm/embedded-abi-compat.patch':prior['changes']['patchSha256'],
                                 'fpc-arm/embedded-thumb-frame.patch':replay.sha(ROOT/'fpc-arm/embedded-thumb-frame.patch')}
    if 'objcopyPaths' in meta:
        assert meta['objcopyPaths'] is True
        key = 'fpc-arm/embedded-objcopy-paths.patch'
        expected[key] = '22089483c52ce04469851de0722adec650ca0b6ca9bf2cb1a18bfbf85e34f8d1'
        assert replay.sha(build/key)==expected[key]
    if 'thumbBareArgs' in meta:
        assert meta['thumbBareArgs'] is True
        for key,digest in (
                ('fpc-arm/embedded-thumb-bare-args.patch','6793be33a222a0864e80f66a67b58136a47a6a8ec9fd2ef0e513032f70d80528'),
                ('fpc-arm/embedded-thumb-sp-width.patch','2ddeeae662b28b185c462c2f908bb44892127b26d4924ee066935cd8792dbc52')):
            expected[key] = digest
            assert replay.sha(build/key)==digest
    assert meta['patchSha256']==expected
    replay.export(ROOT/replay.vendor,replay.source,meta['sourceCommit'],
                  ['rtl/inc','rtl/arm','rtl/embedded','rtl/objpas/objpas.pp'])
    shutil.copytree(ROOT/'tmp/testdeps/unicorn',replay.dest/'tmp/testdeps/unicorn',
                    ignore=shutil.ignore_patterns('__pycache__'))
    replay.compiler.mkdir()
    shutil.copyfile(artifact,replay.compiler/artifact.name)
    shutil.copyfile(artifact,replay.work/'builder.exe')
    replay.probe('builder')
    result = replay.results('builder')
    assert result['tests']==prior['standalone']['tests']
    literals = literal_probe('builder')
    assert literals==prior['standaloneLiterals']
    return dict(manifest=meta,referenceCompilerSha256=prior['standalone']['compilerSha256'],
                sameCompilerSha256=meta['compilerSha256']==prior['standalone']['compilerSha256'],
                controlPairs=result,literals=literals,hardwareTested=False)


def main():
    if not __debug__:
        raise SystemExit('Run Python with assertions enabled.')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--artifact',type=Path,help='verify an existing build instead of rebuilding it')
    args = parser.parse_args()
    failures = bad_inputs()
    artifact = args.artifact
    if artifact is None:
        built = invoke()
        if built.returncode:
            raise RuntimeError(built.stderr)
        path, = built.stdout.splitlines()
        artifact = Path(path)
        assert replay.sha(artifact) in built.stderr
    report = verify(artifact)
    report.update(testSha256=replay.sha(Path(__file__)),negativeTests=failures,rebuilt=args.artifact is None)
    path = replay.work/'verified.json'
    path.write_bytes((json.dumps(report,indent=2)+'\n').encode())
    print(artifact)
    print(path)


if __name__ == '__main__':
    main()
