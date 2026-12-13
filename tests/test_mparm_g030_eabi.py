"""Verify opt-in G030 EABI for mparm, including replay from a different directory."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests')]
import apc
import check_g030_cli as probe

WORK = ROOT/'build/cli-1421'
OPTION = '--g030-eabi'


def legacy(project, *flags, target=probe.CPU):
    return ['-MSF', '-p'+target, '-fo16', '-N'+str(project), *flags, 'ProfileProbe.mpas', 'Calcs.mpas']


class EabiArguments(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.out = base/'out'
        self.project = probe.fixture(base)
        self.pair = [OPTION, 'Compiler Files/ppcrossarm.exe', 'Compiler Files/RTL Units']

    def parse(self, *driver, flags=(), failure=None):
        argv = ['mparm', '--output', str(self.out), *driver, '--', *legacy(self.project, *flags)]
        err = StringIO()
        with patch.object(apc, 'build', return_value={}) as build, redirect_stdout(StringIO()), redirect_stderr(err):
            status = apc.main(argv)
        if failure:
            self.assertEqual(status, 1)
            self.assertIn(failure, err.getvalue())
            build.assert_not_called()
            return
        self.assertEqual((status, err.getvalue()), (0, ''))
        return build.call_args.kwargs

    def test_explicit_pair_is_resolved_and_recorded_once(self):
        result = self.parse(*self.pair)
        expected = tuple(Path(arg).resolve() for arg in self.pair[1:])
        self.assertEqual(result['g030_eabi'], expected)
        meta = result['mparm']
        self.assertEqual(meta['driverArguments'], ['--fpu', 'auto', OPTION, *map(str, expected)])
        self.assertNotIn(OPTION, meta['legacyArguments'])
        other = self.parse(OPTION, self.pair[1], 'Another RTL')
        self.assertNotEqual(meta['argumentsSha256'], other['mparm']['argumentsSha256'])

    def test_build_uses_same_pair_and_rejects_repeated_selection(self):
        argv = ['build', str(self.project), '--output', str(self.out), *self.pair]
        err = StringIO()
        with patch.object(apc, 'build', return_value={}) as build, redirect_stdout(StringIO()), redirect_stderr(err):
            self.assertEqual(apc.main(argv), 0)
            self.assertEqual(build.call_args.kwargs['g030_eabi'], tuple(Path(x).resolve() for x in self.pair[1:]))
            build.reset_mock()
            self.assertEqual(apc.main([*argv, OPTION, 'Different.exe', 'New RTL']), 1)
            build.assert_not_called()
        self.assertIn('ABI001: Duplicate option --g030-eabi', err.getvalue())

    def test_never_select_implicitly(self):
        result = self.parse('--fpc-settings', flags=('-DBG',))
        self.assertIsNone(result['g030_eabi'])
        self.assertNotIn(OPTION, result['mparm']['driverArguments'])

    def test_duplicate_and_legacy_placement_rejected(self):
        self.parse(*self.pair, *self.pair, failure='MPARM001: Duplicate option --g030-eabi')
        self.parse(flags=self.pair, failure='MPARM001: Unsupported option --g030-eabi')
        self.parse(*self.pair, flags=('-UICD',), failure='-UICD requires --fpc-settings')


def linked(argv):
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('compiler', 'units', 'foreign-rtl'):
        parser.add_argument('--'+name, required=True, type=Path)
    args = parser.parse_args(argv)
    exe, units, foreign = args.compiler.resolve(), args.units.resolve(), args.foreign_rtl.resolve()
    WORK.mkdir(parents=True, exist_ok=True)
    job = Path(tempfile.mkdtemp(prefix='eabi-', dir=WORK))
    print(job, flush=True)
    project = probe.fixture(job)
    f401 = project.with_name('Other.mppar')
    f401.write_bytes(project.read_bytes().replace(b'STM32G030F6', b'STM32F401CC'))
    pair = [OPTION, os.path.relpath(exe, ROOT), os.path.relpath(units, ROOT)]
    # Use the caller's directory for path resolution. Import APC from the repository.
    script = probe.AUDIT.replace('runpy.run_path(', 'sys.path.insert(0, str(Path(sys.argv[0]).parent))\nrunpy.run_path(')
    report = dict(compiler=sha256(exe.read_bytes()).hexdigest(), hardwareTested=False, cases={}, errors={})

    def run(tag, cmd, *, profile=None, error=None, cwd=ROOT, output=None, compiler=exe):
        out = output or job/tag
        trace = job/(tag+'.jsonl')
        command = [sys.executable, '-B', '-c', script, trace, ROOT/'apc.py',
                   cmd[0], '--output', out, *cmd[1:]]
        p = subprocess.run(command, cwd=cwd, capture_output=True, timeout=100)
        (job/(tag+'.log')).write_bytes(p.stdout+p.stderr)
        marker = out/'build-result.json'
        print(tag, p.returncode, flush=True)
        if error:
            assert p.returncode == 1 and error.encode() in p.stderr and b'Traceback' not in p.stderr, p.stderr[-500:]
            assert not trace.exists() and not marker.exists() and b'BUILD OK' not in p.stdout
            report['errors'][tag] = error
            return
        assert p.returncode == 0, (p.stdout+p.stderr)[-900:]
        meta = json.loads(marker.read_bytes())
        assert meta['status'] == 'passed' and meta['profile'] == profile and meta['target'] == probe.CPU
        assert meta['abi'] == 'EABI' and meta['abiFlags'] == ['-CaEABI', '-CfSOFT']
        assert meta['compilerSha256'] == meta['rtlCompilerSha256'] == report['compiler']
        assert Path(meta['rtlDirectory']) == units and Path(meta['compilerPath']) == compiler
        assert meta['rtlFingerprint'] == json.loads((units/'rtl-result.json').read_bytes())['fingerprint']
        binary = (out/(probe.NAME+'.bin')).read_bytes()
        assert sha256(binary).hexdigest() == meta['sha256']
        calls = [json.loads(line) for line in trace.read_text().splitlines()]
        actual = [call for call in calls if '-B' in call]
        assert [Path(call[-1]).name.lower() for call in actual] == ['stm32g030.pp', 'profileprobe.pas']
        for call in actual:
            assert Path(call[0]) == compiler and '-Fu'+str(units) in call
            assert [v for v in call if v.startswith(('-Cf','-Ca','-Cp','-O'))] == [
                '-CpARMV6M', '-CaEABI', '-CfSOFT', '-O-' if profile == 'debug' else '-O2']
        row = {key:meta[key] for key in ('profile', 'sha256', 'flashBytes', 'staticRamBytes', 'rtlFingerprint')}
        row.update(probe.execute(out, profile, eabi=True))
        report['cases'][tag] = row
        return meta.get('mparmInvocation'), binary

    # Keep both the executable and the verifier's manifest private for the negative replay.
    private = job/'Separate compiler'/exe.name
    private.parent.mkdir()
    shutil.copyfile(exe, private)
    stamp = private.with_name('build.json')
    shutil.copyfile(exe.with_name('build.json'), stamp)
    main_only = project.with_name('Main only.mppar')
    main_only.write_bytes(project.read_bytes().replace(b'File1=Calcs.mpas\r\n', b''))
    for profile in ('debug', 'release'):
        _, expected = run('build-'+profile, ['build', project, '--profile', profile, *pair], profile=profile)
        opts = [] if profile == 'debug' else ['--profile', profile, '--fpu', 'soft']
        command = ['mparm', *opts, *pair, '--', *legacy(project, '-DBG')]
        info, binary = run('mparm-'+profile, command, profile=profile)
        assert binary == expected and info['effectiveProfile'] == profile
        assert info['profileSource'] == ('-DBG' if profile == 'debug' else '--profile')
        driver = info['driverArguments']
        assert driver.count(OPTION) == 1 and OPTION not in info['legacyArguments']
        i = driver.index(OPTION)
        assert driver[i+1:i+3] == [str(exe), str(units)]
        replay = ['mparm', *driver, '--', *info['legacyArguments']]
        second, data = run('replay-'+profile, replay, cwd=project.parent, profile=profile)
        assert data == expected and second['argumentsSha256'] == info['argumentsSha256']
        # An explicit --unit must not change the legacy list or the actual ABI.
        with_unit = ['mparm', '--fpc-settings', OPTION, private, units, '--profile', profile,
                     '--unit', project.parent/'Calcs.mpas', '--', *legacy(main_only, '-UICD')[:-1]]
        aux, image = run('unit-'+profile, with_unit, profile=profile, compiler=private)
        assert image == expected and aux['positionalSources'] == ['ProfileProbe.mpas']
        assert aux['vendorOptionsOmitted'] == ['-UICD']
        assert b'MPARM003:' in (job/('unit-'+profile+'.log')).read_bytes()
        replay_unit = ['mparm', *aux['driverArguments'], '--', *aux['legacyArguments']]
        again, image = run('unit-replay-'+profile, replay_unit, cwd=project.parent,
                           profile=profile, compiler=private)
        assert image == expected and again['argumentsSha256'] == aux['argumentsSha256']
    manifest = json.loads(stamp.read_bytes())
    manifest['compilerSha256'] = '0'*64
    stamp.write_text(json.dumps(manifest), encoding='utf-8')
    run('changed-stamp', replay_unit, cwd=project.parent, error='ABI002', output=job/'unit-replay-release')
    run('wrong-chip', ['mparm', *pair, '--', *legacy(f401, target='STM32F401CC')], error='ABI001')
    run('device-conflict', ['mparm', *pair, '--', *legacy(project, target='STM32F401CC')], error='MPARM001')
    run('hardware-fpu', ['mparm', *pair, '--fpu', 'hardware', '--', *legacy(project)], error='TARGET003')
    run('vendor', ['mparm', *pair, '--', *legacy(project, '-UICD')], error='MPARM001')
    run('bad-exe', ['mparm', OPTION, job/'absent.exe', units, '--', *legacy(project)], error='ABI002')
    run('foreign-rtl', ['mparm', OPTION, exe, foreign, '--', *legacy(project)], error='ABI002')
    run('overlap', ['mparm', OPTION, exe, job/'overlap', '--', *legacy(project)], error='ABI001')
    run('build-duplicate', ['build', project, OPTION, exe, foreign, *pair], error='ABI001')
    run('duplicate', ['mparm', *pair, *pair, '--', *legacy(project)], error='MPARM001', output=job/'mparm-debug')
    invalid, = (job/'mparm-debug').glob('build-result.*.invalid')
    assert json.loads(invalid.read_bytes())['sha256'] == report['cases']['mparm-debug']['sha256']
    (job/'verified.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    if sys.argv[1:2] == ['--link-probe']:
        linked(sys.argv[2:])
    else:
        unittest.main()
