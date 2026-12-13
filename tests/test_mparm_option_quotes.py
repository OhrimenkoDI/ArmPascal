"""Check quoted mPARM option values at argv boundaries and safe result ownership."""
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
from compat.mparm import parse_mparm

WORK = ROOT/'build/mparm-stage-1122'
TARGETS = ('STM32F401CC', 'STM32F401RC')
PROGRAM = """program QuoteProbe;
uses Converter;
var Results: array[0..2] of DWord;
begin
  Results[0] := ConvertValue(12);
  Results[1] := ConvertValue(19);
  Results[2] := $600D0112;
  while True do;
end.
"""
UNIT = """unit Converter;
interface
function ConvertValue(X: DWord): DWord;
implementation
function ConvertValue(X: DWord): DWord;
begin Result := X * 3 + 2; end;
end.
"""


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace('\n', '\r\n').encode('ascii'))
    return path


class Probe:
    def __init__(self, base, target=TARGETS[0]):
        self.project = write(base/'Test project.mppar', f'[DEVICE]\nName={target}\nClock=84000000\n'
                             '[FILES]\nFile0=QuoteProbe.mpas\nFile1=Converter.mpas\n')
        write(base/'QuoteProbe.mpas', PROGRAM)
        self.unit = write(base/'\u041c\u043e\u0434\u0443\u043b\u0438 ST M4/Converter.mpas', UNIT)
        self.values = {'-N': str(self.project), '-SP': str(self.unit.parent)+'\\',
                       '-P': target, '-FO': '84.000000'}

    def args(self, style='plain', invalid=None, override=None):
        args = ['-MSF']
        for option, value in self.values.items():
            if option == invalid:
                value = override
            elif style != 'plain':
                value = '"' + value + '"'
            if style == 'attached':
                args.append(option.lower()+value)
            else:
                args.extend([option, value])
        return [*args, 'QuoteProbe.mpas', 'Converter.mpas']


def run(out, legacy, profile='debug'):
    return subprocess.run([sys.executable, '-B', str(ROOT/'apc.py'), 'mparm', '--profile', profile,
                           '--output', str(out), '--', *legacy], cwd=ROOT, timeout=90, capture_output=True,
                          text=True, errors='replace')


class OptionQuoteTests(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.p = Probe(self.root/'input')
        self.out = self.root/'out'

    def reject(self, args, expected):
        stderr = StringIO()
        with (patch.object(apc, 'build') as build, redirect_stdout(StringIO()), redirect_stderr(stderr)):
            status = apc.main(['mparm', '--output', str(self.out), '--', *args])
        build.assert_not_called()
        self.assertEqual(status, 1)
        self.assertIn('MPARM001: ' + expected, stderr.getvalue())

    def malformed(self, spellings):
        for option, value in self.p.values.items():
            for style in ('attached', 'split'):
                for spelling in spellings:
                    with self.subTest(option=option, style=style, spelling=spelling):
                        args = self.p.args(style, option, spelling.format(value))
                        self.reject(args, 'Malformed quotes in value for ' + option)
                        self.assertFalse(self.out.exists())

    def test_missing_open_or_close(self):
        self.malformed(('"{}', '{}"'))

    def test_repeated_or_misplaced_quotes(self):
        self.malformed(('""{}""', '"{}""', '""{}', '{}""', 'x"{}"', '"{}"x'))

    def test_empty_or_missing_value(self):
        for option in self.p.values:
            for style in ('attached', 'split'):
                with self.subTest(option=option, style=style):
                    self.reject(self.p.args(style, option, '""'), 'Missing value for ' + option)
            self.reject([option, '-DBG'], 'Missing value for ' + option)

    def test_valid_forms_have_one_normalization(self):
        project, dirs, plds, info = expected = parse_mparm(self.p.args())
        for style in ('attached', 'split'):
            self.assertEqual(parse_mparm(self.p.args(style)), expected)
        self.assertEqual(project, self.p.project)
        self.assertEqual(dirs, [self.p.unit.parent])
        self.assertEqual(plds, [])
        self.assertEqual(info['deviceOption'], TARGETS[0])
        self.assertEqual(info['clockOptionHz'], 84_000_000)

    def test_quoted_values_still_require_valid_device_and_clock(self):
        self.reject(self.p.args('attached', '-P', '"STM32F401RC"'), '-P STM32F401RC differs')
        self.reject(self.p.args('split', '-FO', '"84.000001"'), '-FO 84.000001 MHz differs')
        self.reject(self.p.args('attached', '-FO', '"84.0000000"'), 'Invalid MHz value for -FO')
        _, _, _, info = parse_mparm(self.p.args('split', '-FO', '"84"'))
        self.assertEqual(info['clockOptionHz'], 84_000_000)

    def previous(self):
        self.out.mkdir()
        (self.out/'.build.lock').write_bytes(b'0')
        digest = sha256(self.p.project.read_bytes()).hexdigest()
        data = dict(status='passed', elf=str(self.out/'QuoteProbe.elf'), sha256=sha256(b'bin').hexdigest(),
                    legacyProject=dict(path=str(self.p.project), sha256=digest),
                    mparmInvocation=dict(projectSha256=digest))
        marker = self.out/'build-result.json'
        marker.write_bytes(json.dumps(data).encode())
        return marker

    def test_invalid_project_cannot_retire_previous_report(self):
        marker = self.previous()
        initial = marker.read_bytes()
        for style in ('attached', 'split'):
            for value in ('"{}', '{}"', '""{}""'):
                args = self.p.args(style, '-N', value.format(self.p.project))
                with patch.object(apc, 'backend', side_effect=AssertionError('unexpected lock')):
                    self.reject(args, 'Malformed quotes in value for -N')
                    self.reject(['-Unknown', *args], 'Unsupported option -Unknown')
                self.assertEqual(marker.read_bytes(), initial)

    def test_valid_project_still_retires_owned_report(self):
        marker = self.previous()
        initial = marker.read_bytes()
        self.reject(self.p.args('attached', '-SP', '"bad'), 'Malformed quotes in value for -SP')
        self.assertFalse(marker.exists())
        retired, = self.out.glob('build-result.*.invalid')
        self.assertEqual(retired.read_bytes(), initial)


def check_linked():
    import arm_emulator
    from compat.targets import get_target
    from emulator_version import engine_info
    if not __debug__:
        raise RuntimeError('Assertions required')
    engine_info()
    WORK.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix='linked-', dir=WORK))
    print(root)
    for target in TARGETS:
        p = Probe(root/target/'input with spaces', target)
        for profile in ('debug', 'release'):
            base = root/target/profile
            reference = None
            for style in ('plain', 'split', 'attached'):
                out = base/style
                result = run(out, p.args(style), profile)
                assert result.returncode == 0, (result.stderr, result.stdout)
                marker = out/'build-result.json'
                data = json.loads(marker.read_bytes())
                assert data['target'] == target and data['profile'] == profile
                assert data['compilerSha256'] == data['rtlCompilerSha256']
                info = data['mparmInvocation']
                assert info['clockOptionHz'] == 84_000_000 and info['deviceOption'] == target
                assert info['resolvedInputs']['sources'][1]['path'] == str(p.unit)
                asm = (out/'QuoteProbe.disasm.txt').read_text(encoding='ascii')
                assert len(re.findall(r'\bbl\s+\w+\s+<CONVERTER_\$\$_CONVERTVALUE', asm)) == 2
                binary = (out/'QuoteProbe.bin').read_bytes()
                assert sha256(binary).hexdigest() == data['sha256']
                if reference is None:
                    reference = (info, binary, asm)
                assert reference == (info, binary, asm)
                values, stats = arm_emulator.execute_target(out, 'QuoteProbe', 2, 0x600D0112, get_target(target))
                assert values == [38, 59], values
                print(target, profile, style, stats['cpuModel'], values, data['sha256'])
            for option, value in p.values.items():
                out = base/('bad'+option)
                result = run(out, p.args('attached', option, '"'+value), profile)
                assert result.returncode == 1, (option, result.stdout, result.stderr)
                assert 'MPARM001: Malformed quotes in value for '+option in result.stderr
                assert 'BUILD OK' not in result.stdout and not out.exists()
            previous = marker.read_bytes()
            result = run(marker.parent, ['-Unknown', '-N"'+str(p.project)], profile)
            assert result.returncode == 1 and 'Unsupported option -Unknown' in result.stderr
            assert marker.read_bytes() == previous
            print(target, profile, 'four malformed values rejected, ambiguous project report preserved')


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        check_linked()
    else:
        unittest.main()
