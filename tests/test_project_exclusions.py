"""Excluding a project source must not silently bring it back via --unit."""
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

from test_mparm_multi import Probe, ROOT, PROJECT, write, apc

WORK = ROOT/'build/ordinary-units-1052'
TARGETS = ('STM32F401CC', 'STM32F401RC')


def args(p, out, unit, profile='debug'):
    return ['build', str(p.project), '--include-dir', str(p.listed.parent),
            '--exclude-unit', 'Adjust.mpas', '--unit', str(unit), '--unit', str(p.extra),
            '--output', str(out), '--profile', profile]


class ProjectExclusions(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(tmp.cleanup)
        self.p = Probe(Path(tmp.name))
        self.out = self.p.base/'out'
        self.out.mkdir()
        (self.out/'build-result.json').write_bytes(b'{}')

    def check_rejected(self, unit, selected):
        before = selected.read_bytes()
        errors = StringIO()
        with (redirect_stderr(errors), redirect_stdout(StringIO()),
              patch.object(apc, 'build_locked', side_effect=AssertionError('reached compiler'))):
            self.assertEqual(apc.main(args(self.p, self.out, unit)), 1)
        for part in ('PROJ001', 'excluded unit Adjust.mpas', str(selected)):
            self.assertIn(part, errors.getvalue())
        self.assertEqual(selected.read_bytes(), before)
        self.assertFalse((self.out/'build-result.json').exists())

    def test_explicit_reintroduction(self):
        self.check_rejected(self.p.listed, self.p.listed)

    def test_hardlink_reintroduction(self):
        alias = self.p.base/'Alias.mpas'
        alias.hardlink_to(self.p.listed)
        self.check_rejected(alias, self.p.listed)

    def test_retained_alias_in_files(self):
        p = self.p
        alias = p.base/'Retained.mpas'
        alias.hardlink_to(p.listed)
        write(p.project, PROJECT+'File2=Retained.mpas\n')
        self.check_rejected(p.own, p.listed)

    def test_explicit_root_wins(self):
        p = self.p
        local = p.base/'Adjust.mpas'
        local.write_bytes(p.listed.read_bytes())
        self.check_rejected(local, local)

    def test_identical_copy_is_a_distinct_file(self):
        p = self.p
        local = p.base/'Adjust.mpas'
        local.write_bytes(p.listed.read_bytes())
        with patch.object(apc, 'build_locked', return_value={}) as build, redirect_stdout(StringIO()):
            self.assertEqual(apc.main(args(p, self.out, p.listed)), 0)
        self.assertEqual(build.call_args.args[0], [p.program, p.listed, p.extra])

    def test_missing_excluded_file_may_be_replaced(self):
        p = self.p
        write(p.project, PROJECT.replace('Adjust.mpas', 'absent/Adjust.mpas'))
        cmd = args(p, self.out, p.own)
        cmd[cmd.index('Adjust.mpas')] = 'absent/Adjust.mpas'
        with patch.object(apc, 'build_locked', return_value={}) as build, redirect_stdout(StringIO()):
            self.assertEqual(apc.main(cmd), 0)
        self.assertEqual(build.call_args.args[0], [p.program, p.own, p.extra])


def linked():
    if not __debug__:
        raise RuntimeError('Assertions required')
    sys.path.insert(0, str(ROOT/'tmp/testdeps'))
    from arm_emulator import execute_target
    from compat.targets import get_target
    rows = []
    for target in TARGETS:
        p = Probe(WORK/'linked'/target)
        write(p.project, PROJECT.replace('STM32F401CC', target))
        for profile in ('debug', 'release'):
            out = p.base/profile
            accepted = []
            for source in (p.own, p.listed, p.own):
                result = subprocess.run([sys.executable, '-B', str(ROOT/'apc.py'), *args(p, out, source, profile)],
                                        cwd=p.base, capture_output=True, timeout=90)
                marker = out/'build-result.json'
                if source == p.listed:
                    assert result.returncode == 1 and b'PROJ001' in result.stderr, result.stderr
                    assert b'excluded unit Adjust.mpas' in result.stderr and not marker.exists()
                    assert b'BUILD OK' not in result.stdout
                    continue
                assert not result.returncode, result.stderr
                meta = json.loads(marker.read_bytes())
                assert meta['target'] == target and meta['profile'] == profile
                project = meta['legacyProject']
                assert project['excludedUnits'] == ['Adjust.mpas']
                assert project['additionalSources'] == [str(p.own), str(p.extra)]
                code = (out/'Multi.disasm.txt').read_text('ascii')
                assert len(re.findall(r'\bbl\s+\w+\s+<ADJUST_\$\$_SCALEVALUE', code)) == 3
                assert len(re.findall(r'\bbl\s+\w+\s+<ADJUSTEXTRA_\$\$_PLUSTWO', code)) == 2
                values, _ = execute_target(out, 'Multi', 3, 0x600D0092, get_target(target))
                assert values == [22, 45, 0], values
                assert meta['sha256'] == sha256((out/'Multi.bin').read_bytes()).hexdigest()
                accepted.append(meta['sha256'])
            assert len(accepted) == 2 and accepted[0] == accepted[1]
            rows.append(dict(target=target, profile=profile, sha256=accepted[0], values=values))
            print(target, profile, accepted[0], values)
    (WORK/'verified.json').write_bytes((json.dumps(rows, indent=2)+'\n').encode())


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        linked()
    else:
        unittest.main()
