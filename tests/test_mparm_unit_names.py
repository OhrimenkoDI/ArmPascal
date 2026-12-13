"""Check explicit vendor-library and Pascal module identity after preprocessing."""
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

WORK = ROOT/'build/mparm-stage-1020'
MANIFEST = '[DEVICE]\nName=STM32F401CC\nClock=84000000\n[FILES]\nFile0=CheckName.mpas\n'
MAIN = """program CheckName;
var Results: array[0..2] of DWord;
begin
  Results[0] := PlusSeven(13);
  Results[1] := PlusSeven(101);
  Results[2] := $600D0102;
  while True do;
end.
"""
MODULE = """{ unit Decoy; }
{$IFDEF DIFFERENT_NAME}
unit MasseExtra;
{$ELSE}
unit mAsSe;
{$ENDIF}
interface
function PlusSeven(X: DWord): DWord;
implementation
function PlusSeven(X: DWord): DWord;
begin Result := X + 7; end;
end.
"""


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace('\n', '\r\n').encode('ascii'))
    return path


def probe(root, out, *, file='Masse', rule='Mass.emcl', operand='MASS.EMCL',
          profile='debug', different=False, dual=False, cli=False):
    manifest = write(root/'CheckName.mppar', MANIFEST)
    write(root/'CheckName.mpas', MAIN.replace('PlusSeven(101)', 'PlusNine(101)') if dual else MAIN)
    unit = write(root/(file+'.mpas'), MODULE)
    rules = ['--emcl-unit', f'{rule}={unit}']
    operands = [operand]
    if dual:
        text = MODULE.replace('mAsSe;', 'MasseExtra;').replace('PlusSeven', 'PlusNine').replace('X + 7', 'X + 9')
        extra = write(root/'MasseExtra.mpas', text)
        rules.extend(['--emcl-unit', f'Ma\u00df.emcl={extra}'])
        operands.insert(0, 'Ma\u00df.EMCL')
    flags = [str(write(root/'Names.pld', 'DIFFERENT_NAME\n'))] if different else []
    args = ['mparm', '--profile', profile, '--output', str(out), '--fpc-settings',
            *rules, '--', '-MSF', '-N', str(manifest), *operands, *flags, 'CheckName.mpas']
    if cli:
        run = subprocess.run([sys.executable, '-B', str(ROOT/'apc.py'), *args], cwd=ROOT, timeout=90,
                             text=True, errors='replace', capture_output=True)
        return run.returncode, run.stdout, run.stderr
    stdout, stderr = StringIO(), StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        rc = apc.main(args)
    return rc, stdout.getvalue(), stderr.getvalue()


class UnitNamesTests(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root/'out'

    def reject(self, fragment, **kwargs):
        with patch.object(apc, 'translate', side_effect=AssertionError('reached translation')):
            rc, stdout, stderr = probe(self.root, self.out, **kwargs)
        self.assertEqual(rc, 1, stderr)
        self.assertIn('MPARM001:', stderr)
        self.assertIn(fragment, stderr)
        self.assertNotIn('BUILD OK', stdout)
        self.assertFalse((self.out/'build-result.json').exists())
        self.assertFalse((self.out/'generated').exists())

    def test_different_library_names_in_both_directions(self):
        for kwargs in (dict(rule='Ma\u00df.emcl'), dict(operand='Ma\u00df.EMCL')):
            with self.subTest(**kwargs):
                self.reject('No project migration rule', **kwargs)

    def test_near_builtin_library_does_not_count_as_builtin(self):
        from compat.mparm import parse_mparm
        manifest = write(self.root/'CheckName.mppar', MANIFEST)
        args = ['-N', str(manifest)]
        *_, info = parse_mparm([*args, '__Lib_String.emcl'], fpc_settings=True)
        self.assertEqual(info['vendorLibrariesReplaced'], ['__Lib_String.emcl'])
        with self.assertRaisesRegex(ValueError, 'MPARM001: No project migration rule'):
            parse_mparm([*args, '__Lib_\u017ftring.emcl'], fpc_settings=True)

    def test_paired_case_is_supported(self):
        for rule, operand in [('mAsS.emcl', 'MASS.EMCL'),
                              ('\u041c\u0430\u0441\u0441\u0430.emcl', '\u041c\u0410\u0421\u0421\u0410.EMCL')]:
            with self.subTest(rule=rule), patch.object(apc, 'build') as build:
                rc, _, err = probe(self.root, self.out, rule=rule, operand=operand)
                self.assertEqual(rc, 0, err)
                row, = build.call_args.kwargs['mparm']['vendorUnits']
                self.assertEqual(row['library'], operand)

    def test_sharp_s_filename_is_not_an_ascii_unit(self):
        self.reject('Ma\u00dfe.mpas(5,6) Error: MPARM001: Pascal replacement for MASS.EMCL: '
                    'declared unit mAsSe does not match filename stem Ma\u00dfe', file='Ma\u00dfe')

    def test_preprocessor_selects_actual_identifier_and_location(self):
        self.reject('Masse.mpas(3,6) Error: MPARM001: Pascal replacement for MASS.EMCL: '
                    'declared unit MasseExtra does not match filename stem Masse', different=True)

    def test_post_link_verification_checks_name_independently(self):
        from compat.mparm import verify_unit_links
        source = write(self.root/'Ma\u00dfe.mpas', MODULE)
        generated = write(self.root/'Masse.pas', 'unit Masse;')
        rule = dict(library='Mass.emcl', source=str(source), unit=source.stem,
                    sha256=sha256(source.read_bytes()).hexdigest())
        translated = [(None, None, {'unit': 'CheckName'}),
                      (generated, 'unit Masse;', {'kind': 'unit', 'unit': 'Masse'})]
        asm = '08000000 <main>:\n 8000000: f000 f801 bl 8000006 <MASSE_$$_PLUSSEVEN>'
        with self.assertRaisesRegex(ValueError, 'MPARM001: Pascal replacement source mismatch'):
            verify_unit_links([rule], [self.root/'CheckName.mpas', source], translated, asm)


def check_linked():
    import arm_emulator
    from compat.targets import get_target
    from emulator_version import engine_info
    if not __debug__:
        raise RuntimeError('Assertions required')
    engine_info()
    cases = {'single': {}, 'dual': dict(dual=True), 'wrong-header': dict(different=True),
             'wrong-file': dict(file='Ma\u00dfe'), 'wrong-library': dict(rule='Ma\u00df.emcl')}
    for profile in ('debug', 'release'):
        for name, options in cases.items():
            root = WORK/'inputs'/name
            out = WORK/profile/name
            rc, stdout, err = probe(root, out, profile=profile, cli=True, **options)
            marker = out/'build-result.json'
            if name.startswith('wrong'):
                assert rc == 1 and 'MPARM001:' in err, err
                assert 'BUILD OK' not in stdout and not marker.exists()
                assert not (out/'generated').exists() and not (out/'CheckName.elf').exists()
                print(profile, name, 'rejected before generation')
                continue
            assert rc == 0, err
            data = json.loads(marker.read_bytes())
            assert data['compilerSha256'] == data['rtlCompilerSha256']
            assert data['profile'] == profile and data['target'] == 'STM32F401CC'
            assert data['sha256'] == sha256((out/'CheckName.bin').read_bytes()).hexdigest()
            asm = (out/'CheckName.disasm.txt').read_text(encoding='ascii')
            calls = re.findall(r'\bbl\s+\w+\s+<([^>]+)>', asm)
            expected = [('MASS.EMCL', 'Masse', 'PLUSSEVEN')]
            if name == 'dual':
                expected.append(('Ma\u00df.EMCL', 'MasseExtra', 'PLUSNINE'))
            rules = data['mparmInvocation']['vendorUnits']
            for row, (library, unit, routine) in zip(rules, expected, strict=True):
                source = root/(unit+'.mpas')
                assert row['library'] == library and row['unit'] == unit
                assert row['source'] == str(source) and row['sha256'] == sha256(source.read_bytes()).hexdigest()
                target, = row['linkedCalls']
                assert target.startswith(unit.upper()+'_$$_'+routine+'$')
                assert calls.count(target) == (1 if name == 'dual' else 2)
            values, stats = arm_emulator.execute_target(out, 'CheckName', 2, 0x600D0102, get_target('STM32F401CC'))
            assert values == [20, 110 if name == 'dual' else 108], values
            print(profile, name, values, stats['cpuModel'], data['sha256'])


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        check_linked()
    else:
        unittest.main()
