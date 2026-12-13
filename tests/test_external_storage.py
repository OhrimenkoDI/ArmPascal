"""Legacy public external storage and an explicitly owned Pascal replacement."""
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests'), str(ROOT/'tmp/testdeps')]
import apc
from compat.frontend import CompatibilityError
from compat.project_scope import SourceScope, plan_imports

WORK = ROOT/'build/externals-1102'
PROGRAM = """program Dispatch;
uses Storage;
var Results: array[0..4] of DWord;
    Cell: Byte;
function DoubleValue(P:^Byte):Byte;
begin Result:=P^*2;end;
begin
  Cell:=19;
  Shared.Next:=@DoubleValue;
  Shared.Bias:=4;
  Results[0]:=SizeOf(Shared);
  Results[1]:=Step(@Cell);
  Shared.Bias:=9;
  Results[2]:=Step(@Cell);
  Results[3]:=Cell;
  Results[4]:=$600D1102;
  while true do;
end.
"""
HEADER = """unit Storage;
interface
type TTransform=function(P:^Byte):Byte;
     TState=record Next:^TTransform; Bias:Byte; end;
var Shared:TState;
"""
LEGACY = HEADER+"""    {binding} ExTeRnAl;
function Step(P:^Byte):Byte; external;
implementation end.
"""
OWNED = HEADER+"""function Step(P:^Byte):Byte;
implementation
function Step(P:^Byte):Byte;
begin Result:=Shared.Next^(P)+Shared.Bias;end;
end.
"""


def write(path, source):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(source.replace('\n','\r\n').encode('ascii'))
    return path


def prepare(folder, target):
    project = write(folder/'Dispatch.mppar', f'[DEVICE]\nName={target}\nClock=84000000\n'
                    '[FILES]\nFile0=Dispatch.mpas\nFile1=Storage.mpas\n')
    write(folder/'Dispatch.mpas', PROGRAM)
    write(folder/'Storage.mpas', LEGACY)
    owned = write(folder/'owned/Storage.mpas', OWNED)
    return project, owned


def command(project, owned, profile, via_mparm):
    out = project.parent/('mparm' if via_mparm else 'build')/profile
    common = ['--profile', profile, '--output', str(out)]
    if owned:
        common.extend(['--exclude-unit', 'Storage.mpas'])
    if via_mparm:
        options = ['--emcl-unit', 'Transform.emcl='+str(owned)] if owned else []
        vendor = ['Transform.emcl'] if owned else []
        return out, ['mparm', '--fpc-settings', *options, *common, '--', '-MSF', '-N', str(project),
                     *vendor, 'Dispatch.mpas', 'Storage.mpas']
    options = ['--unit', str(owned)] if owned else []
    return out, ['build', str(project), *options, *common]


class PublicExternalTests(unittest.TestCase):
    def test_external_storage_is_not_a_new_declaration(self):
        for clause in ('external;', "external name 'Slot';", "external 'Vendor';"):
            src = 'unit Memory;interface var A, B: DWord; {tag}\n  '+clause+' implementation end.'
            with self.subTest(clause=clause), self.assertRaises(CompatibilityError) as caught:
                SourceScope(src, 'Memory.mpas', 'unit').exports()
            exc = caught.exception
            self.assertEqual((exc.path, exc.code, exc.line, exc.column), ('Memory.mpas', 'MP028', 2, 3))
            self.assertIn('EXTERNAL storage', exc.message)
            self.assertIn('A, B', exc.message)
            self.assertIn('unit Memory', exc.message)

    def test_identifier_lookalikes_and_comments(self):
        text = ('unit Storage;interface var Shared:Word; {external;} ExternalCount:Byte; '
                'const LabelText=\'external\'; implementation end.')
        exports = SourceScope(text, 'Storage.mpas', 'unit').exports()
        self.assertEqual([e.token.text for e in exports], ['Shared', 'ExternalCount', 'LabelText'])

    def test_external_routine_has_its_own_validation(self):
        src = 'unit Storage;interface function Fetch(X:Word):Word;external;implementation end.'
        exports = SourceScope(src, 'Storage.mpas', 'unit').exports()
        self.assertEqual([(e.token.text, e.kind) for e in exports], [('Fetch', 'routine')])

    def test_unrelated_missing_separator(self):
        src = 'unit Storage;interface var Shared Word;implementation end.'
        with self.assertRaisesRegex(CompatibilityError, 'Expected a public declaration separator'):
            plan_imports([PROGRAM, src], ['Dispatch.mpas', 'Storage.mpas'])

    def test_public_callback_variable_and_owned_replacement(self):
        with self.assertRaisesRegex(CompatibilityError, 'EXTERNAL storage.*Shared'):
            plan_imports([PROGRAM, LEGACY], ['Dispatch.mpas', 'Storage.mpas'])
        self.assertEqual(plan_imports([PROGRAM, OWNED], ['Dispatch.mpas', 'owned/Storage.mpas']), (0, '', []))

    def test_conditional_and_source_positions(self):
        WORK.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=WORK) as tmp:
            project, _ = prepare(Path(tmp), 'STM32F401CC')
            legacy = project.parent/'Storage.mpas'
            for enabled in (False, True):
                directive = '{$IFDEF USE_EXTERN}\n    external;\n{$ENDIF}\n'
                write(legacy, OWNED.replace('var Shared:TState;\n', 'var Shared:TState;\n'+directive))
                out, options = command(project, None, 'release', False)
                if enabled:
                    options += ['--define', 'USE_EXTERN']
                err = StringIO()
                with (redirect_stderr(err), redirect_stdout(StringIO()),
                      patch('compat.rtl.ensure_compact_rtl', side_effect=RuntimeError('reached RTL'))):
                    self.assertEqual(apc.main(options), 1)
                if enabled:
                    self.assertIn('Storage.mpas(7,5) Error: MP028: Unsupported EXTERNAL', err.getvalue())
                else:
                    self.assertIn('reached RTL', err.getvalue())
                self.assertFalse((out/'build-result.json').exists())


def linked():
    from arm_emulator import execute_target
    from compat.targets import get_target
    if not __debug__:
        raise RuntimeError('Assertions required')
    rows = []
    for target in ('STM32F401CC', 'STM32F401RC'):
        project, owned = prepare(WORK/target, target)
        source = project.parent/'Storage.mpas'
        original = source.read_bytes()
        for profile in ('debug', 'release'):
            images = []
            for via_mparm in (False, True):
                out, opts = command(project, owned, profile, via_mparm)
                log = StringIO()
                with redirect_stderr(log), redirect_stdout(StringIO()):
                    assert apc.main(opts) == 0, log.getvalue()
                marker = out/'build-result.json'
                meta = json.loads(marker.read_bytes())
                selection = meta['legacyProject']
                assert meta['target'] == target and meta['profile'] == profile
                assert selection['excludedUnits'] == ['Storage.mpas']
                assert selection['additionalSources'] == [str(owned)]
                code = (out/'Dispatch.disasm.txt').read_text('ascii')
                entry = r'STORAGE_\$\$_STEP\$PBYTE\$\$BYTE'
                assert len(re.findall(r'\bbl\s+\w+ <'+entry+'>', code)) == 2
                body = re.search(r'^\w+ <'+entry+r'>:\n(.*?)(?:\n\n|\Z)', code, re.M | re.S)
                assert body and re.search(r'\bblx\s+r\d+', body[1])
                values, _ = execute_target(out, 'Dispatch', 4, 0x600D1102, get_target(target))
                assert values == [8, 42, 47, 19], values
                image = sha256((out/'Dispatch.bin').read_bytes()).hexdigest()
                assert image == meta['sha256']
                images.append(image)
                if via_mparm:
                    mapping, = meta['mparmInvocation']['vendorUnits']
                    assert mapping['linkedCalls'] == ['STORAGE_$$_STEP$PBYTE$$BYTE']
                    assert mapping['sha256'] == sha256(owned.read_bytes()).hexdigest()
                _, opts = command(project, None, profile, via_mparm)
                err = StringIO()
                with redirect_stderr(err), redirect_stdout(StringIO()):
                    assert apc.main(opts) == 1
                assert 'Storage.mpas(6,15) Error: MP028: Unsupported EXTERNAL' in err.getvalue(), err.getvalue()
                assert not marker.exists() and source.read_bytes() == original
                rows.append(dict(target=target, profile=profile, mparm=via_mparm, sha256=image,
                                 compiler=meta['compilerSha256'], values=values,
                                 flash=meta['flashBytes'], ram=meta['staticRamBytes']))
            assert images[0] == images[1]
    (WORK/'verified.json').write_bytes((json.dumps(rows, indent=2)+'\n').encode())
    print(len(rows), 'images verified, original rejected in every mode')


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        linked()
    else:
        unittest.main()
