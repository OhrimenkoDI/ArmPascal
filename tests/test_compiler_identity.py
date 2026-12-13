"""CLI provenance, independent of application projects and hardware."""
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import apc
from compat.compiler_identity import compiler_version, identify

WORK = ROOT / 'build/compiler-identity'
FPC = ROOT / 'fpc-arm/source/compiler/ppcrossarm.exe'
PROGRAM = """program IdentityProbe;
var Results: array[0..2] of DWord;
function PlusFive(x: DWord): DWord;
begin
  Result := x + 5;
end;
begin
  Results[0] := PlusFive(37);
  Results[1] := PlusFive(66);
  Results[2] := $600D0093;
  while True do;
end.
"""
PROJECT = """[DEVICE]
Name=STM32F401CC
Clock=84000000
[FILES]
File0=IdentityProbe.mpas
"""


def inputs(folder):
    for suffix, content in [('mpas', PROGRAM), ('mppar', PROJECT)]:
        path = folder / ('IdentityProbe.' + suffix)
        path.write_bytes(content.replace('\n', '\r\n').encode('ascii'))


def mparm(folder, output, profile):
    return ['mparm', '--profile', profile, '--output', str(output), '--', '-MSF', '-N',
            str(folder / 'IdentityProbe.mppar'), 'IdentityProbe.mpas']


class IdentityTests(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.compiler = self.folder / 'example.exe'
        self.compiler.write_bytes(b'local sample')
        self.digest = sha256(self.compiler.read_bytes()).hexdigest()
        self.marker = self.folder / 'rtl-result.json'
        self.fields = dict(architecture='ARMV7EM', fpu='FPV4_S16', compilerSha256=self.digest)
        self.write_rtl()

    def write_rtl(self, **changes):
        data = dict(self.fields, **changes)
        fingerprint = sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        self.marker.write_text(json.dumps(dict(inputs=data, status='passed', fingerprint=fingerprint)))
        return fingerprint

    def identity(self):
        return identify(self.compiler, self.folder, 'ARMV7EM', 'FPV4_S16')

    def test_hash_comes_from_binary(self):
        self.assertEqual(self.identity()['compilerSha256'], self.digest)
        self.compiler.write_bytes(b'different sample')
        with self.assertRaisesRegex(ValueError, 'TOOL002:.*SHA-256'):
            self.identity()

    def test_full_rtl_has_no_provenance(self):
        result = identify(self.compiler, None, 'ARMV6M', 'SOFT')
        self.assertEqual(result['compilerSha256'], self.digest)
        self.assertIsNone(result['rtlCompilerSha256'])
        self.assertNotIn('rtlFingerprint', result)

    def test_unreadable_or_unverified_rtl(self):
        data = json.loads(self.marker.read_bytes())
        for value in ('{', '[]', '{}', json.dumps(dict(data, status='failed')),
                      json.dumps(dict(data, fingerprint='0'*64))):
            self.marker.write_text(value)
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, '^TOOL002:'):
                self.identity()
        self.marker.unlink()
        with self.assertRaisesRegex(ValueError, '^TOOL002:'):
            self.identity()

    def test_inconsistent_target_or_compiler(self):
        for changes in (dict(architecture='ARMV6M'), dict(fpu='SOFT'), dict(compilerSha256=None)):
            self.write_rtl(**changes)
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, '^TOOL002:'):
                self.identity()

    def test_version_failure(self):
        with patch('subprocess.check_output', side_effect=subprocess.TimeoutExpired('query', 1)):
            with self.assertRaisesRegex(ValueError, '^TOOL001:'):
                compiler_version(self.compiler)

    def reject(self, during_link, *, full=False):
        inputs(self.folder)
        out = self.folder / 'out'
        out.mkdir()
        marker = out / 'build-result.json'
        marker.write_text('{"status":"passed"}')
        if not during_link:
            self.write_rtl(compilerSha256='0'*64)

        def fake_link(cfg, profile, backend):
            self.assertTrue(during_link)
            self.assertTrue(cfg['deferResultPublication'])
            self.assertFalse(marker.exists())
            (out / 'IdentityProbe.bin').write_bytes(b'test only')
            if full:
                # The G030 backend writes a provisional marker even when publication is deferred.
                marker.write_text('{"status":"passed"}')
            else:
                self.write_rtl(sourceHashes={'file': 'different'})
            print('BUILD OK')
            return {}

        args = mparm(self.folder, out, 'debug')
        if full:
            args = ['build', str(self.folder / 'IdentityProbe.mpas'), '--output', str(out),
                    '--target', 'STM32G030F6', '--rtl-profile', 'full']
        digests = [self.digest, 'b'*64 if full else self.digest]
        stdout, stderr = StringIO(), StringIO()
        with (patch('compat.rtl.ensure_compact_rtl', return_value=self.folder),
              patch('compat.compiler_identity.sha', side_effect=digests),
              patch('compat.compiler_identity.compiler_version', return_value='3.2.2'),
              patch('compat.armbuild.build', side_effect=fake_link),
              redirect_stdout(stdout), redirect_stderr(stderr)):
            status = apc.main(args)
        self.assertEqual(status, 1)
        self.assertIn('TOOL003:' if during_link else 'TOOL002:', stderr.getvalue())
        self.assertFalse(marker.exists())
        self.assertNotIn('BUILD OK', stdout.getvalue())
        self.assertFalse((out / 'IdentityProbe.bin').exists())
        if during_link:
            self.assertEqual(len(list(out.glob('IdentityProbe.bin.*.invalid'))), 1)

    def test_cli_changed_compiler_with_full_rtl(self):
        self.reject(True, full=True)

    def test_cli_mismatch_before_compilation(self):
        self.reject(False)

    def test_cli_changed_rtl_during_link(self):
        self.reject(True)


def check_linked():
    import arm_emulator
    from compat.targets import get_target
    from emulator_version import engine_info
    if not __debug__:
        raise RuntimeError('Assertions required')
    engine_info()
    WORK.mkdir(parents=True, exist_ok=True)
    inputs(WORK)
    compiler_hash = sha256(FPC.read_bytes()).hexdigest()
    version = subprocess.check_output([str(FPC), '-n', '-iV'], text=True).strip()
    print('FPC', version, compiler_hash)
    for profile in ('debug', 'release'):
        images = []
        for mode in ('mparm', 'repeat', 'build', 'full'):
            out = WORK / 'after' / profile / mode
            full = mode == 'full'
            target = 'STM32G030F6' if full else 'STM32F401CC'
            args = mparm(WORK, out, profile)
            if mode in ('build', 'full'):
                args = ['build', str(WORK / 'IdentityProbe.mpas'), '--profile', profile, '--output', str(out),
                        '--target', target, '--rtl-profile', 'full' if full else 'compact']
            run = subprocess.run([sys.executable, '-B', str(ROOT/'apc.py'), *args],
                                 cwd=ROOT, capture_output=True, timeout=90)
            assert run.returncode == 0, (run.stderr, run.stdout)
            result = json.loads((out / 'build-result.json').read_bytes())
            assert result['profile'] == profile and result['target'] == target
            assert Path(result['compilerPath']) == FPC and result['compilerVersion'] == version
            assert result['compilerSha256'] == compiler_hash
            image = (out / 'IdentityProbe.bin').read_bytes()
            assert result['sha256'] == sha256(image).hexdigest()
            if full:
                assert result['rtlCompilerSha256'] is None and 'rtlFingerprint' not in result
            else:
                fingerprint = result['rtlFingerprint']
                rtl = ROOT / 'build/compat-rtl' / fingerprint[:16] / 'rtl-result.json'
                record = json.loads(rtl.read_bytes())
                assert result['rtlCompilerSha256'] == record['inputs']['compilerSha256'] == compiler_hash
                assert fingerprint == record['fingerprint']
                images.append((image, fingerprint))
            asm = (out / 'IdentityProbe.disasm.txt').read_text(encoding='ascii')
            assert len(re.findall(r'\bbl\s+\w+\s+<[^>]*PLUSFIVE', asm)) == 2
            values, stats = arm_emulator.execute_target(out, 'IdentityProbe', 2, 0x600D0093, get_target(target))
            assert values == [42, 71], values
            print(profile, mode, stats['cpuModel'], values, len(image), result['sha256'])
        assert images[0] == images[1] == images[2]


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        check_linked()
    else:
        unittest.main()
