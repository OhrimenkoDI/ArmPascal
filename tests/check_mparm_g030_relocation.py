"""Replay mparm G030 projects across a private relocation of an immutable Git export."""
import argparse
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
REV = '2f9f211a91e494f3cb077002f8db621184f42e39'
WORK = ROOT/'build/cli-1441'
COMPILER = Path('Candidate kit/bin/ppcrossarm.exe')
NORMAL = Path('fpc-arm/source/compiler/ppcrossarm.exe')
EABI_HASH = '7306e36814b484d9808530f5287f2732fbd06135f295f55740d2fd076a260f06'
STANDARD_HASH = '2a363b037823de42eb1ebba1058d7371ed2fd996fd04a6a8a62d7501a17c5cb8'


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def export(repo, revision, dest, files):
    data = subprocess.check_output(['git', '--no-replace-objects', '-C', repo, 'archive',
                                    '--format=zip', revision, *files])
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert all((dest/name).resolve().is_relative_to(dest) for name in archive.namelist())
        archive.extractall(dest)


def git_dir(repo):
    return Path(subprocess.check_output(['git', '-C', repo, 'rev-parse', '--absolute-git-dir'], text=True).strip())


def environment(dest):
    # Both immutable revisions are available to git archive. Neither clone is modified.
    return dict(os.environ, GIT_DIR=str(git_dir(ROOT)), GIT_WORK_TREE=str(dest),
                GIT_ALTERNATE_OBJECT_DIRECTORIES=str(git_dir(ROOT/'fpc-arm/source')/'objects'))


def prepare(dest, compiler):
    export(ROOT, REV, dest, ['apc.py', 'compat', 'upstream.lock.json', 'vscode-arm-pascal/backend',
                             'fpc-arm/board', 'fpc-arm/build_embedded_eabi.py', 'fpc-arm/build_embedded_rtl.py',
                             'tests/check_g030_cli.py', 'tests/arm_emulator.py'])
    pinned = json.loads((dest/'upstream.lock.json').read_bytes())['fpc']['commit']
    export(ROOT/'fpc-arm/source', pinned, dest/'fpc-arm/source',
           ['rtl/inc', 'rtl/arm', 'rtl/embedded', 'rtl/objpas/objpas.pp'])
    for original, relative, expected in ((ROOT/NORMAL, NORMAL, STANDARD_HASH),
                                         (compiler, COMPILER, EABI_HASH)):
        (dest/relative).parent.mkdir(parents=True)
        shutil.copyfile(original, dest/relative)
        assert digest(dest/relative) == expected
    shutil.copyfile(compiler.with_name('build.json'), (dest/COMPILER).with_name('build.json'))


def runtime(dest):
    # Use the same Git archive root for the FPC source revision from the alternate object store.
    cmd = [sys.executable, '-I', '-S', '-B', 'fpc-arm/build_embedded_rtl.py', '--target', 'STM32G030F6',
           '--compiler', dest/COMPILER, '--source-repo', dest]
    proc = subprocess.run(cmd, cwd=dest, env=environment(dest), capture_output=True, timeout=120, text=True)
    assert not proc.returncode, proc.stderr[-1300:]
    rtl = Path(proc.stdout.strip())
    assert rtl.is_relative_to(dest/'build')
    print('RTL', rtl, flush=True)
    return rtl


def replay(metadata):
    return [*metadata['driverArguments'], '--', *metadata['legacyArguments']]


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', required=True, type=Path)
    compiler = parser.parse_args().compiler.resolve()
    WORK.mkdir(exist_ok=True, parents=True)
    job = Path(tempfile.mkdtemp(prefix='r-', dir=WORK)).resolve()
    print(job, flush=True)
    original, moved = job/'Original checkout', job/'Relocated ARM checkout'
    prepare(original, compiler)
    sys.path[:0] = [str(original/'tests'), str(original), str(ROOT/'tmp/testdeps')]
    import check_g030_cli as sample
    from compat.targets import get_target
    assert get_target(sample.CPU).cpu == 'cortex-m0plus'
    project = sample.fixture(original)
    rtl = runtime(original)
    report = dict(revision=REV, hardwareTested=False, standard=STANDARD_HASH, eabi=EABI_HASH,
                  cases={}, rejected={})
    script = sample.AUDIT.replace('runpy.run_path(', 'sys.path.insert(0,str(Path(sys.argv[0]).parent))\nrunpy.run_path(')
    baseline = {}

    def invoke(dest, tag, argv, mode, explicit, *, repeat=False, failure=None, fresh=False, inherited=False):
        cwd = dest/'Probe Files' if repeat else dest
        trace = job/(tag+'.jsonl')
        out = dest/'build'/('empty output' if fresh else 'shared output')
        marker = out/'build-result.json'
        if inherited:
            old_marker = marker.read_bytes()
            old_image = Path(json.loads(old_marker)['elf'])
            assert old_image.is_relative_to(original) and not old_image.exists()
        command = [sys.executable, '-B', '-c', script, trace, dest/'apc.py', 'mparm', '--output', out, *argv]
        p = subprocess.run(command, cwd=cwd, env=environment(dest), capture_output=True, timeout=100)
        (job/(tag+'.log')).write_bytes(p.stdout+p.stderr)
        print(tag, p.returncode, flush=True)
        if failure:
            assert p.returncode == 1 and failure.encode() in p.stderr and b'Traceback' not in p.stderr, p.stderr[-700:]
            assert not trace.exists() and b'BUILD OK' not in p.stdout
            if inherited:
                # A copied build-result.json still names the previous directory. It does not
                # establish ownership of this output and must not be rewritten on parse failure.
                assert marker.read_bytes() == old_marker
                report['inheritedMarkerUnchanged'] = True
            else:
                assert not marker.exists()
            report['rejected'][tag] = failure
            return
        assert p.returncode == 0, (tag, p.stderr[-900:])
        data = json.loads(marker.read_bytes())
        assert data['status'] == 'passed' and data['target'] == sample.CPU and data['profile'] == mode
        selected = dest/(COMPILER if explicit else NORMAL)
        assert Path(data['compilerPath']) == selected
        assert data['compilerSha256'] == data['rtlCompilerSha256'] == digest(selected)
        assert Path(data['legacyProject']['path']) == project and Path(data['elf']).parent == out
        info = data['mparmInvocation']
        assert info['effectiveProfile'] == mode and info['legacyArguments'].count(str(project)) == 1
        driver = info['driverArguments']
        if explicit:
            assert data['abi'] == 'EABI' and data['abiFlags'] == ['-CaEABI', '-CfSOFT']
            assert Path(data['rtlDirectory']) == rtl and driver.count('--g030-eabi') == 1
            index = driver.index('--g030-eabi')
            assert driver[index+1:index+3] == [str(selected), str(rtl)]
            directory = rtl
        else:
            assert '--g030-eabi' not in driver and not {'abi','rtlDirectory','abiFlags'}.intersection(data)
            directory = dest/'build/compat-rtl'/data['rtlFingerprint'][:16]
        assert data['rtlFingerprint'] == json.loads((directory/'rtl-result.json').read_bytes())['fingerprint']
        calls = [json.loads(line) for line in trace.read_text().splitlines()]
        actual = [call for call in calls if '-B' in call]
        assert [Path(call[-1]).name.lower() for call in actual] == ['stm32g030.pp','profileprobe.pas']
        for call in actual:
            assert Path(call[0]) == selected and '-Fu'+str(directory) in call and '-FE.' in call
            flags = [x for x in call if x.startswith(('-Cf','-Ca','-Cp','-O'))]
            abi = ['-CaEABI','-CfSOFT'] if explicit else []
            assert flags == ['-CpARMV6M', *abi, '-O-' if mode == 'debug' else '-O2']
        image = (out/(sample.NAME+'.bin')).read_bytes()
        assert sha256(image).hexdigest() == data['sha256']
        execution = sample.execute(out, mode, eabi=explicit)
        key = mode, explicit
        result = image, execution, data['rtlFingerprint']
        assert baseline.setdefault(key,result) == result
        row = {k:data[k] for k in ('profile','sha256','flashBytes','staticRamBytes','rtlFingerprint')}
        row.update(explicit=explicit, command=info['argumentsSha256'], **execution)
        report['cases'][tag] = row
        return info

    def suite(dest, label):
        saved = {}
        for mode in ('debug', 'release'):
            for explicit in (False, True):
                pair = ['--g030-eabi', COMPILER, rtl.relative_to(dest)] if explicit else []
                args = [*pair, '--profile', mode, '--', '-MSF', '-DBG', '-p'+sample.CPU, '-fo16',
                        '-N'+str(project.relative_to(dest)), 'ProfileProbe.mpas', 'Calcs.mpas']
                tag = label+'-'+mode+('-eabi' if explicit else '-native')
                info = invoke(dest, tag, args, mode, explicit)
                second = invoke(dest, tag+'-replay', replay(info), mode, explicit, repeat=True)
                assert second['argumentsSha256'] == info['argumentsSha256']
                saved[mode, explicit] = info
        return saved

    first = suite(original, 'initial')
    # Only the new, private export changes names. Never rename a working checkout.
    assert job.parent == WORK.resolve() and original.resolve().parent == moved.resolve().parent == job
    assert not moved.exists() and not original.is_symlink()
    original.rename(moved)
    previous = project
    project = moved/previous.relative_to(original)
    copied = moved/rtl.relative_to(original)
    for explicit in (False, True):
        raw = replay(first['release', explicit])
        invoke(moved, 'old-project-'+str(int(explicit)), raw, 'release', explicit, repeat=True,
               failure='MPARM001: Cannot read -N project', fresh=not explicit, inherited=explicit)
    raw[raw.index(str(previous))] = str(project)
    invoke(moved, 'old-compiler', raw, 'release', True, repeat=True, failure='ABI002:', fresh=True)
    assert b'build.json' in (job/'old-compiler.log').read_bytes()
    raw[raw.index(str(original/COMPILER))] = str(moved/COMPILER)
    invoke(moved, 'old-rtl', raw, 'release', True, repeat=True, failure='ABI002:', fresh=True)
    assert b'rtl-result.json' in (job/'old-rtl.log').read_bytes()
    raw[raw.index(str(rtl))] = str(copied)
    assert '-Fu'+str(rtl) in json.loads((copied/'compiler-args.json').read_bytes())
    invoke(moved, 'copied-rtl', raw, 'release', True, repeat=True,
           failure='ABI002: RTL failed: Modified or relocated compiler-args.json')
    # Ordinary ABI needs only the new manifest location in this two-file fixture.
    for mode in ('debug', 'release'):
        native = replay(first[mode, False])
        native[native.index(str(previous))] = str(project)
        invoke(moved, 'manifest-only-'+mode, native, mode, False, repeat=True)
    rtl = runtime(moved)
    assert copied != rtl and '-Fu'+str(rtl) in json.loads((rtl/'compiler-args.json').read_bytes())
    second = suite(moved, 'relocated')
    assert all(first[key]['argumentsSha256'] != second[key]['argumentsSha256'] for key in first)
    for mode in ('debug', 'release'):
        assert baseline[mode,False][0] != baseline[mode,True][0]
    (job/'verified.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
