"""The G030 backend must never expose an unverified success at APC's public path."""
from contextlib import redirect_stdout, redirect_stderr
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import re
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import apc
import compat.armbuild as armbuild
from compat.g030_publication import G030Backend, _stage_commands

WORK = ROOT / 'build/g030-publication'
PROJECT = b'[DEVICE]\r\nName=STM32G030F6\r\nClock=16000000\r\n[FILES]\r\nFile0=GateProbe.mpas\r\n'
PROGRAM = b'program GateProbe;\r\nvar Results: array[0..2] of DWord;\r\n' \
          b'function Offset(X:DWord): DWord;\r\nbegin Result:=X+7; end;\r\n' \
          b'begin\r\n  Results[0]:=Offset(19);\r\n  Results[1]:=Offset(78);\r\n' \
          b'  Results[2]:=$600D0094;\r\n  while True do;\r\nend.\r\n'


class OutputPathTests(unittest.TestCase):
    def test_compiler_only_and_restore_after_failure(self):
        compiler = Path('ppcrossarm.exe')
        stage = Path('one output')/'.g0-stage'
        original = lambda args,cwd,log=None: args
        backend = SimpleNamespace(checked=original)
        flags = ['-FE'+str(stage), '-Fu'+str(stage)]
        with self.assertRaisesRegex(ValueError, 'BUILD002'):
            with _stage_commands(backend,stage,compiler):
                self.assertEqual(backend.checked([compiler,*flags],stage),[compiler,'-FE.',flags[1]])
                self.assertEqual(backend.checked(['as',*flags],stage),['as',*flags])
                backend.checked([compiler,*flags],stage.parent)
        self.assertIs(backend.checked,original)

    def test_missing_or_duplicate_output_flag(self):
        compiler = Path('ppcrossarm.exe')
        stage = Path('one output')/'.g0-stage'
        backend = SimpleNamespace(checked=None)
        with _stage_commands(backend,stage,compiler):
            for flags in ([], ['-FE.'], ['-FE'+str(stage)]*2):
                with self.subTest(flags=flags), self.assertRaisesRegex(ValueError,'BUILD002'):
                    backend.checked([compiler,*flags],stage)
        self.assertIsNone(backend.checked)

    def test_plain_path_leaves_runner_unchanged(self):
        backend = SimpleNamespace(checked=None)
        with _stage_commands(backend,Path('normal')/'.g0-stage',Path('ppcrossarm.exe')):
            self.assertIsNone(backend.checked)


class PublicationTests(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)
        self.cfg = dict(output=self.out, name='Demo')
        self.marker = self.out / 'build-result.json'
        self.notes = self.out / 'notes.txt'
        self.notes.write_text('keep')

    def fake_backend(self, cfg, profile):
        stage = cfg['output']
        self.assertNotEqual(stage, self.out)
        self.assertEqual(stage.parent, self.out)
        (stage / 'build-result.json').write_text('{"status":"passed"}')
        self.assertFalse(self.marker.exists())
        for ext in ('.elf', '.bin', '.hex', '.symbols.txt', '.disasm.txt', '.o', '.ppu'):
            (stage / ('Demo' + ext)).write_bytes(b'data')
        (stage / 'build.log').write_text('diagnostics')
        (stage / 'notes.txt').write_text('private')
        return dict(status='passed', elf=str(stage / 'Demo.elf'))

    def check_private(self):
        self.assertFalse(self.marker.exists())
        self.assertFalse(list(self.out.glob('.g0-*')))
        self.assertEqual(self.notes.read_text(), 'keep')
        self.assertEqual((self.out / 'build.log').read_text(), 'diagnostics')

    def test_existing_stage_is_not_reused_or_removed(self):
        stage = self.out / '.g0-stage'
        stage.mkdir()
        (stage / 'notes.txt').write_text('keep')
        with self.assertRaises(FileExistsError):
            G030Backend(None).build(self.cfg, 'debug')
        self.assertEqual((stage / 'notes.txt').read_text(), 'keep')

    def test_cli_preserves_occupied_workspace(self):
        source = self.out / 'GateProbe.mpas'
        source.write_bytes(PROGRAM)
        out = self.out / 'build'
        stage = out / '.g0-stage'
        stage.mkdir(parents=True)
        for name in ('GateProbe.bin', 'build-result.json', 'notes.txt'):
            (stage / name).write_bytes(b'keep')
        (out / 'GateProbe.bin').write_bytes(b'previous image')
        (out / 'build-result.json').write_bytes(b'previous result')
        before = {path.name: path.read_bytes() for path in stage.iterdir()}
        stderr = StringIO()
        with (patch('compat.compiler_identity.sha', return_value='b'*64),
              patch('compat.compiler_identity.compiler_version', return_value='3.2.2'),
              redirect_stderr(stderr), redirect_stdout(StringIO())):
            status = apc.main(['build', str(source), '--output', str(out), '--rtl-profile', 'full'])
        self.assertEqual(status, 1)
        self.assertIn('BUILD002:', stderr.getvalue())
        self.assertIn(str(stage), stderr.getvalue())
        self.assertFalse((out / 'build-result.json').exists())
        self.assertEqual((out / 'GateProbe.bin').read_bytes(), b'previous image')
        self.assertEqual({path.name: path.read_bytes() for path in stage.iterdir()}, before)

    def test_only_artifacts_leave_backend(self):
        result = G030Backend(SimpleNamespace(build=self.fake_backend)).build(self.cfg, 'debug')
        self.assertEqual(result['elf'], str(self.out / 'Demo.elf'))
        self.check_private()
        for ext in ('.elf', '.bin', '.hex', '.symbols.txt', '.disasm.txt', '.o', '.ppu'):
            self.assertEqual((self.out / ('Demo' + ext)).read_bytes(), b'data')

    def test_backend_raises_after_preliminary_success(self):
        def fail(cfg, profile):
            self.fake_backend(cfg, profile)
            raise RuntimeError('link failed')

        (self.out / 'Demo.bin').write_bytes(b'old')
        with self.assertRaisesRegex(RuntimeError, 'link failed'):
            G030Backend(SimpleNamespace(build=fail)).build(self.cfg, 'release')
        self.check_private()
        self.assertFalse((self.out / 'Demo.bin').exists())

    def test_incomplete_artifact_set(self):
        def partial(cfg, profile):
            result = self.fake_backend(cfg, profile)
            (cfg['output'] / 'Demo.hex').unlink()
            return result

        with self.assertRaisesRegex(ValueError, 'BUILD001'):
            G030Backend(SimpleNamespace(build=partial)).build(self.cfg, 'debug')
        self.check_private()
        self.assertFalse((self.out / 'Demo.elf').exists())

    def test_invalid_name_rejected_before_removing_images(self):
        previous = self.out / 'Demo.bin'
        previous.write_bytes(b'old')
        with self.assertRaisesRegex(ValueError, 'BUILD001'):
            G030Backend(None).build(dict(self.cfg, name='./Demo'), 'debug')
        self.assertEqual(previous.read_bytes(), b'old')

    def test_complete_document_at_rename(self):
        payload = dict(status='passed', compilerSha256='a'*64)
        rename = Path.replace
        observed = []

        def observe(source, target):
            self.assertFalse(self.marker.exists())
            self.assertEqual(source.parent, self.out)
            self.assertEqual(target, self.marker)
            observed.append(json.loads(source.read_bytes()))
            return rename(source, target)

        with patch.object(Path, 'replace', observe):
            apc._publish_result(self.marker, payload)
        self.assertEqual(observed, [payload])
        self.assertEqual(json.loads(self.marker.read_bytes()), payload)

    def test_rename_error_cleans_private_file(self):
        with patch.object(Path, 'replace', side_effect=PermissionError('locked')):
            with self.assertRaisesRegex(PermissionError, 'locked'):
                apc._publish_result(self.marker, {'status': 'passed'})
        self.assertEqual(list(self.out.iterdir()), [self.notes])


def run_probe(out, profile, rtl, fail):
    from compat import compiler_identity
    source = WORK / 'GateProbe.mpas'
    observed = []
    original = armbuild.build
    real_sha = compiler_identity.sha

    def observe(cfg, profile, backend):
        result = original(cfg, profile, backend)
        observed.append((out / 'build-result.json').exists())
        return result

    def change_after_link(path):
        actual = real_sha(path)
        return 'a'*64 if observed and fail else actual

    stdout, stderr = StringIO(), StringIO()
    with (patch.object(armbuild, 'build', side_effect=observe),
          patch.object(compiler_identity, 'sha', side_effect=change_after_link),
          redirect_stdout(stdout), redirect_stderr(stderr)):
        if rtl == 'compact':
            args = ['mparm', '--output', str(out), '--profile', profile, '--', '-MSF',
                    '-N', str(source.with_suffix('.mppar')), source.name]
        else:
            args = ['build', str(source), '--output', str(out), '--profile', profile,
                    '--target', 'STM32G030F6', '--rtl-profile', rtl]
        status = apc.main(args)
    assert observed == [False], (observed, stderr.getvalue())
    assert not list(out.glob('.g0-*')) and not list(out.glob('.result-*'))
    marker = out / 'build-result.json'
    if fail:
        code = 'TOOL003:' if rtl == 'full' else 'TOOL002:'
        assert status == 1 and code in stderr.getvalue(), stderr.getvalue()
        assert 'BUILD OK' not in stdout.getvalue() and not marker.exists()
        assert not (out / 'build-statistics.json').exists()
        for ext in ('bin', 'hex', 'elf'):
            assert not (out / f'GateProbe.{ext}').exists()
            assert any(out.glob(f'GateProbe.{ext}.*.invalid'))
        print(profile, rtl, 'rejected', code, 'no public marker')
        return
    assert status == 0 and 'BUILD OK' in stdout.getvalue(), stderr.getvalue()
    data = json.loads(marker.read_bytes())
    assert data['profile'] == profile and data['rtlProfile'] == rtl
    if rtl == 'compact':
        assert data['mparmInvocation']['projectSha256'] == sha256(PROJECT).hexdigest()
    assert Path(data['elf']) == out / 'GateProbe.elf' and Path(data['elf']).is_file()
    assert data['compilerSha256'] == sha256(Path(data['compilerPath']).read_bytes()).hexdigest()
    stats = json.loads((out / 'build-statistics.json').read_bytes())
    functions = [f for f in stats['functions'] if 'OFFSET' in f['name']]
    assert any(Path(f['source']['path']) == source for f in functions)
    asm = (out / 'GateProbe.disasm.txt').read_text(encoding='ascii')
    assert len(re.findall(r'\bbl\s+\w+\s+<[^>]*OFFSET', asm)) == 2
    image = (out / 'GateProbe.bin').read_bytes()
    assert data['sha256'] == stats['sha256'] == sha256(image).hexdigest()
    return image


def check_linked():
    import arm_emulator
    from compat.targets import get_target
    from emulator_version import engine_info
    if not __debug__:
        raise RuntimeError('Assertions required')
    engine_info()
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / 'GateProbe.mpas').write_bytes(PROGRAM)
    (WORK / 'GateProbe.mppar').write_bytes(PROJECT)
    for profile in ('debug', 'release'):
        for rtl in ('full', 'compact'):
            out = WORK / 'checked' / profile / rtl
            images = []
            for fail in (False, True, False):
                image = run_probe(out, profile, rtl, fail)
                if fail:
                    continue
                values, stats = arm_emulator.execute_target(out, 'GateProbe', 2, 0x600D0094,
                                                            get_target('STM32G030F6'))
                assert values == [26, 85], values
                images.append((image, (out / 'GateProbe.elf').read_bytes()))
                print(profile, rtl, stats['cpuModel'], values, len(image), sha256(image).hexdigest())
            assert images[0] == images[1]


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        check_linked()
    else:
        unittest.main()
