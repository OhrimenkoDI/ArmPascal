"""Early mPARM errors must retire only our own unchanged success marker."""
from contextlib import contextmanager, redirect_stderr
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import apc

WORK = ROOT / 'build/mparm-stale'
MANIFEST = b'[DEVICE]\r\nName=STM32F401CC\r\nClock=84000000\r\n[FILES]\r\nFile0=Probe.mpas\r\n'


class MparmStaleTests(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.project = self.base / 'My Project.mppar'
        self.project.write_bytes(MANIFEST)
        self.out = self.base / 'result'
        self.out.mkdir()
        self.marker = self.out / 'build-result.json'
        self.lock = self.out / '.build.lock'

    def previous(self):
        self.lock.write_bytes(b'0')
        (self.out / 'Probe.elf').write_bytes(b'ELF')
        (self.out / 'Probe.bin').write_bytes(b'BIN')
        (self.out / 'notes.txt').write_bytes(b'keep')
        (self.out / 'build-statistics.json').write_bytes(b'{}')
        digest = sha256(MANIFEST).hexdigest()
        data = {'status': 'passed', 'elf': str(self.out / 'Probe.elf'),
                'sha256': sha256(b'BIN').hexdigest(),
                'legacyProject': {'path': str(self.project), 'sha256': digest},
                'mparmInvocation': {'projectSha256': digest}}
        self.marker.write_text(json.dumps(data))
        return data

    def reject(self, *args):
        stderr = StringIO()
        with redirect_stderr(stderr), patch.object(apc, 'build') as build:
            rc = apc.main(['mparm', '--output', str(self.out), '--', *args])
        self.assertEqual(rc, 1)
        self.assertIn('MPARM001:', stderr.getvalue())
        build.assert_not_called()
        return stderr.getvalue()

    def snapshot(self):
        return {p.name: p.read_bytes() for p in self.out.iterdir()}

    def test_retire_same_project_preserves_all_other_files(self):
        self.previous()
        initial = self.snapshot()
        old = initial.pop(self.marker.name)
        self.reject('-UICD', '-n"' + str(self.project) + '"')
        self.assertFalse(self.marker.exists())
        retired, = self.out.glob('build-result.*.invalid')
        self.assertEqual(retired.read_bytes(), old)
        after = self.snapshot()
        after.pop(retired.name)
        self.assertEqual(after, initial)

    def test_empty_and_absent_directories(self):
        self.reject('-N', str(self.project), '-UNKNOWN')
        self.assertEqual(self.snapshot(), {})
        self.out = self.base / 'absent'
        self.reject('-N', str(self.project), '-UNKNOWN')
        self.assertFalse(self.out.exists())

    def test_busy_directory(self):
        self.previous()
        before = self.snapshot()
        with apc.backend().project_lock(self.out):
            self.reject('-N', str(self.project), '-FO16')
        self.assertEqual(self.snapshot(), before)

    def test_unrelated_or_ambiguous_project(self):
        self.previous()
        before = self.snapshot()
        for args in ([], ['-Nother.mppar'], ['-N', str(self.project), '-Nother.mppar']):
            self.reject('-UNKNOWN', *args)
            self.assertEqual(self.snapshot(), before)

    def test_foreign_or_invalid_metadata(self):
        data = self.previous()
        for contents in ('not JSON', '[]', '{}', '{"status":"passed"}',
                         json.dumps(dict(data, mparmInvocation=None)),
                         json.dumps(dict(data, mparmInvocation={'projectSha256': '0' * 64})),
                         json.dumps(dict(data, elf=str(self.base / 'Probe.elf')))):
            self.marker.write_text(contents)
            before = self.snapshot()
            with patch.object(apc, 'backend', side_effect=AssertionError('foreign lock')):
                self.reject('-N', str(self.project), '-FO16')
            self.assertEqual(self.snapshot(), before)

    def test_output_must_be_strictly_inside_build(self):
        self.previous()
        before = self.snapshot()
        with patch.object(apc, 'ROOT', self.base):
            self.reject('-N', str(self.project), '-FO16')
        self.assertEqual(self.snapshot(), before)
        self.out = self.base / 'build'
        self.out.mkdir()
        self.marker = self.out / 'build-result.json'
        self.lock = self.out / '.build.lock'
        self.previous()
        before = self.snapshot()
        with patch.object(apc, 'ROOT', self.base):
            self.reject('-N', str(self.project), '-FO16')
        self.assertEqual(self.snapshot(), before)

    def test_do_not_create_or_initialize_a_foreign_lock(self):
        self.previous()
        self.lock.unlink()
        for raw in (None, b'', b'X', b'foreign'):
            if raw is not None:
                self.lock.write_bytes(raw)
            before = self.snapshot()
            self.reject('-N', str(self.project), '-FO16')
            self.assertEqual(self.snapshot(), before)

    def test_concurrent_publication_survives(self):
        self.previous()
        newer = self.marker.read_bytes() + b'\n'

        def publish_and_reject(*args, **kwargs):
            self.marker.write_bytes(newer)
            raise ValueError('MPARM001: test concurrent publication')

        with patch('compat.mparm.parse_mparm', side_effect=publish_and_reject):
            self.reject('-N', str(self.project), '-FO16')
        self.assertEqual(self.marker.read_bytes(), newer)

    def test_recheck_after_taking_lock(self):
        self.previous()
        newer = self.marker.read_bytes() + b'\n'
        module = apc.backend()
        original_lock = module.project_lock

        @contextmanager
        def republish(output):
            with original_lock(output):
                self.marker.write_bytes(newer)
                yield

        with patch.object(apc, 'backend', return_value=module), patch.object(module, 'project_lock', republish):
            self.reject('-N', str(self.project), '-FO16')
        self.assertEqual(self.marker.read_bytes(), newer)

    def test_rename_error_keeps_primary_diagnostic_and_report(self):
        self.previous()
        before = self.snapshot()
        with patch.object(Path, 'rename', side_effect=PermissionError('test denial')):
            log = self.reject('-N', str(self.project), '-FO16')
        self.assertIn('MPARM004:', log)
        self.assertIn('differs from the project clock', log)
        self.assertEqual(self.snapshot(), before)

    def test_linked_marker_is_untouched(self):
        self.previous()
        (self.base / 'also-mine.json').hardlink_to(self.marker)
        before = self.snapshot()
        self.reject('-N', str(self.project), '-FO16')
        self.assertEqual(self.snapshot(), before)


def check_linked():
    if not __debug__:
        raise RuntimeError('Assertions required')
    source = WORK / 'inputs'
    source.mkdir(parents=True, exist_ok=True)
    project = source / 'Probe.mppar'
    project.write_bytes(MANIFEST)
    (source / 'Probe.mpas').write_bytes(b'program Probe;\r\nbegin\r\n  while True do;\r\nend.\r\n')
    for profile in ('debug', 'release'):
        out = WORK / profile
        marker = out / 'build-result.json'
        args = [sys.executable, '-B', str(ROOT/'apc.py'), 'mparm',
                '--output', str(out), '--profile', profile, '--', '-MSF']

        def invoke(*legacy):
            return subprocess.run([*args, *legacy], cwd=ROOT, capture_output=True, timeout=90)

        def success():
            run = invoke('-N', str(project), '-fo84')
            assert run.returncode == 0, (run.stderr, run.stdout)
            result = json.loads(marker.read_bytes())
            assert result['status'] == 'passed' and result['profile'] == profile
            assert sha256((out / 'Probe.bin').read_bytes()).hexdigest() == result['sha256']
            return result['sha256']

        digest = success()
        previous = marker.read_bytes()
        archives = set(out.glob('build-result.*.invalid'))
        files = {path: path.read_bytes() for path in out.iterdir() if path.is_file() and path != marker}
        failure = invoke('-UICD', '-N' + str(project))
        assert failure.returncode == 1 and b'MPARM001:' in failure.stderr, failure.stderr
        assert not marker.exists(), 'stale successful build-result.json'
        retired, = set(out.glob('build-result.*.invalid')) - archives
        assert retired.read_bytes() == previous
        assert all(path.read_bytes() == content for path, content in files.items())
        assert success() == digest
        print(profile, digest, 'success -> MPARM001 -> identical rebuild')


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        check_linked()
    else:
        unittest.main()
