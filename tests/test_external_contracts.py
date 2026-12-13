"""Public EXTERNAL contracts checked before an explicit Pascal unit substitution."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests'), str(ROOT/'tmp/testdeps')]
import apc
from compat.frontend import CompatibilityError
from compat.project_scope import SourceScope
from compat.external_contracts import compare, inventory

WORK = ROOT/'build/cc-1340'
DECL = """unit Storage;
var Shared: DWord;
    {first} external;
    Limit: Word; external;
function Update(X: Word): DWord; external;
procedure Clear; external;
implementation end.
"""
PROVIDER = """unit Storage;
var Shared: DWord;
    Limit: Word;
function Update(Value: Word): DWord;
procedure Clear;
implementation
function Update(Value: Word): DWord;
begin
  Shared:=Shared+Value;
  Result:=Shared+Limit;
end;
procedure Clear;
begin
  Shared:=0;
  Limit:=0;
end;
end.
"""
MAIN = """program CheckBindings;
uses Storage;
var Results: array[0..4] of DWord;
begin
  Shared:=$80010005;
  Limit:=$0102;
  Results[0]:=SizeOf(Shared);
  Results[1]:=Update($FF00);
  Results[2]:=Shared;
  Clear;
  Results[3]:=Shared+Limit;
  Results[4]:=$600D1340;
  while true do;
end.
"""


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace('\n','\r\n').encode('ascii'))
    return path


def prepare(folder, target, replacement):
    project = write(folder/'CheckBindings.mppar', f'[DEVICE]\nName={target}\nClock=84000000\n'
                    '[FILES]\nFile0=CheckBindings.mpas\nFile1=Storage.mpas\n')
    write(folder/'CheckBindings.mpas', MAIN)
    legacy = write(folder/'Storage.mpas', DECL)
    provider = write(folder/'own/Storage.mpas', replacement)
    return project, legacy, provider


def command(project, profile, provider=None):
    out = project.parent/('owned' if provider else 'without-replacement')/profile
    options = ['--exclude-unit', 'Storage.mpas', '--emcl-unit', 'Arithmetic.emcl='+str(provider)] if provider else []
    vendor = ['Arithmetic.emcl'] if provider else []
    return out, ['mparm', '--fpc-settings', *options, '--profile', profile, '--output', str(out),
                 '--', '-MSF', '-N', str(project), *vendor, 'CheckBindings.mpas', 'Storage.mpas']


def build(options, rc):
    err = StringIO()
    with redirect_stderr(err), redirect_stdout(StringIO()):
        status = apc.main(options)
    assert status == rc, (status, err.getvalue())
    return err.getvalue()


def scope(source):
    return SourceScope(source, 'Storage.mpas', 'unit')


class ExternalContracts(unittest.TestCase):
    def test_inventory_and_first_diagnostic(self):
        actual = inventory(scope(DECL))
        self.assertEqual([(e['name'], e['kind'], e['line'], e['column']) for e in actual], [
            ('Shared','var',3,13), ('Limit','var',4,18), ('Update','routine',5,34), ('Clear','routine',6,18)])
        with self.assertRaises(CompatibilityError) as caught:
            scope(DECL).exports()
        self.assertEqual((caught.exception.line, caught.exception.column), (3,13))
        self.assertIn('2 variable(s), 2 routine(s)', caught.exception.message)

    def test_public_only_and_identifier_lookalikes(self):
        src = ("unit Storage; const LabelText='external'; var x,y:Word; {external} eXtErNaL; "
               "ExternalCount:Word; implementation var Hidden:Word;external; end.")
        self.assertEqual([r['name'] for r in inventory(scope(src))], ['x','y'])

    def test_renamed_formals_and_storage(self):
        rows = compare(scope(DECL), scope(PROVIDER))
        self.assertEqual([r['shape'] for r in rows], [
            ('var','dword'), ('var','word'), ('function', ('word',), 'dword'), ('procedure', (), None)])

    def test_grouped_pointer_parameters(self):
        declaration = 'unit Storage;function Pick(P,Q:^Byte):Byte;external;implementation end.'
        provider = 'unit Storage;function Pick(X:^byte; Y:^Byte):Byte;implementation end.'
        result, = compare(scope(declaration), scope(provider))
        self.assertEqual(result['shape'], ('function', ('^byte','^byte'), 'byte'))

    def test_owned_callback_field_must_match(self):
        from test_external_storage import LEGACY, OWNED
        contracts = compare(scope(LEGACY),scope(OWNED))
        self.assertEqual([row['name'] for row in contracts], ['Shared','Step'])
        for before, after in (('Bias:Byte','Bias:Word'),
                              ('Next:^TTransform; Bias:Byte;', 'Bias:Byte; Next:^TTransform;'),
                              ('P:^Byte):Byte;', 'P:^Byte; N:Byte):Byte;'),
                              ('P:^Byte):Byte;', 'P:^Byte):Word;'),
                              ('TState=record', 'TState=packed record'),
                              ('Next:^TTransform', 'Next:DWord'),
                              ('Bias:Byte;', 'Next:Byte;'),
                              ('Next:^TTransform', 'Next:^TState')):
            with self.subTest(after=after), self.assertRaisesRegex(CompatibilityError, 'MP028'):
                compare(scope(LEGACY),scope(OWNED.replace(before,after,1)))

    def test_reject_different_shapes(self):
        for before, after in (('Shared: DWord','Shared: Byte'),('Limit: Word','Limit: Byte'),
                              ('Value: Word','Value: Byte'), ('Value: Word','var Value: Word'),
                              ('Value: Word','A,B: Word'), ('Word): DWord','Word): Byte'),
                              ('procedure Clear;', 'function Clear:Byte;'),
                              ('Shared: DWord;', 'Shared: DWord; absolute $20000100;'),
                              ('Shared: DWord;', 'Shared: DWord; external;'),
                              ('Shared: DWord;', 'Shared,shared: DWord;'),
                              ('Shared: DWord;', ''),('Storage;', 'Other;'),
                              ('Storage;', 'Storage; uses Types;'),
                              ('Storage;', 'Storage; type Word=Byte;')):
            with self.subTest(after=after), self.assertRaisesRegex(CompatibilityError,'MP028'):
                compare(scope(DECL), scope(PROVIDER.replace(before,after)))

    def test_unsupported_alias_and_empty_input(self):
        for text in (DECL.replace('external;', "external name 'Slot';"), PROVIDER):
            with self.subTest(text=text), self.assertRaisesRegex(CompatibilityError,'MP028'):
                compare(scope(text), scope(PROVIDER))

    def test_later_malformed_declaration_cannot_hide_first_error(self):
        with self.assertRaises(CompatibilityError) as exc:
            scope(DECL.replace('Limit:', 'Limit')).exports()
        self.assertEqual((exc.exception.line, exc.exception.column), (3,13))
        self.assertIn('Shared', exc.exception.message)

    def test_conditional_and_cli(self):
        import subprocess
        WORK.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=WORK) as tmp:
            _, old, new = prepare(Path(tmp), 'STM32F401CC', PROVIDER)
            write(new, PROVIDER.replace('Shared: DWord;', '{$IFDEF SHORT}Shared: Byte;{$ELSE}Shared: DWord;{$ENDIF}'))
            args = [sys.executable,'-B','-m','compat.external_contracts',str(old),'--replacement',str(new)]
            ok = subprocess.run(args,cwd=ROOT,capture_output=True,text=True)
            self.assertEqual(ok.returncode,0,ok.stderr)
            data = json.loads(ok.stdout)
            self.assertEqual(len(data['matchedDeclarations']),4)
            self.assertFalse(data['checkedBinaryABI'] or data['checkedImplementation'])
            bad = subprocess.run([*args,'--define','SHORT'],cwd=ROOT,capture_output=True,text=True)
            self.assertEqual(bad.returncode,1)
            self.assertIn('Storage.mpas(2,19) Error: MP028:', bad.stderr)
            self.assertFalse(bad.stdout)


def linked():
    from arm_emulator import execute_target
    from compat.targets import get_target
    from compat.external_contracts import _scope
    if not __debug__:
        raise RuntimeError('Assertions required')
    rows = []
    for target in ('STM32F401CC', 'STM32F401RC'):
        for profile in ('debug', 'release'):
            project, old, own = prepare(WORK/'after'/target, target, PROVIDER)
            original = old.read_bytes()
            contracts = compare(_scope(old, []), _scope(own, []))
            assert len(contracts)==4
            out, options = command(project, profile, own)
            assert 'MPARM005' in build(options,0)
            meta = json.loads((out/'build-result.json').read_bytes())
            assert meta['target']==target and meta['profile']==profile
            assert meta['sha256']==sha256((out/'CheckBindings.bin').read_bytes()).hexdigest()
            code=(out/'CheckBindings.disasm.txt').read_text('ascii')
            for entry in (r'UPDATE\$WORD\$\$LONGWORD','CLEAR'):
                assert len(re.findall(r'\bbl\s+\w+ <STORAGE_\$\$_'+entry+'>',code)) == 1
            values, _ = execute_target(out, 'CheckBindings',4,0x600D1340,get_target(target))
            assert values==[4,0x80020007,0x8001FF05,0],values
            assert meta['mparmInvocation']['vendorUnits'][0]['sha256']==sha256(own.read_bytes()).hexdigest()
            rows.append(dict(target=target,profile=profile,values=values,sha256=meta['sha256'],
                             compiler=meta['compilerSha256'],flash=meta['flashBytes'],ram=meta['staticRamBytes']))
            blocked, opts = command(project, profile)
            assert '2 variable(s), 2 routine(s)' in build(opts,1)
            assert not (blocked/'build-result.json').exists()
            assert old.read_bytes()==original
    # A different replacement implements an actual callback through a shared record.
    from test_external_storage import LEGACY, OWNED, PROGRAM
    assert len(compare(scope(LEGACY),scope(OWNED))) == 2
    for target in ('STM32F401CC', 'STM32F401RC'):
        project, old, own = prepare(WORK/'record'/target, target, OWNED)
        write(old, LEGACY)
        write(project.parent/'CheckBindings.mpas', PROGRAM.replace('Dispatch;', 'CheckBindings;'))
        for profile in ('debug', 'release'):
            out, options = command(project, profile, own)
            assert 'MPARM005' in build(options,0)
            meta = json.loads((out/'build-result.json').read_bytes())
            code = (out/'CheckBindings.disasm.txt').read_text('ascii')
            entry = r'STORAGE_\$\$_STEP\$PBYTE\$\$BYTE'
            assert len(re.findall(r'\bbl\s+\w+ <'+entry+'>',code)) == 2
            body = re.search(r'^\w+ <'+entry+r'>:\n(.*?)(?:\n\n|\Z)', code, re.M | re.S)
            assert body and re.search(r'\bblx\s+r\d+', body[1])
            values, _ = execute_target(out, 'CheckBindings',4,0x600D1102,get_target(target))
            assert values==[8,42,47,19], values
            assert meta['target']==target and meta['profile']==profile
            assert meta['sha256']==sha256((out/'CheckBindings.bin').read_bytes()).hexdigest()
            rows.append(dict(target=target,profile=profile,values=values,sha256=meta['sha256'],
                             compiler=meta['compilerSha256'],flash=meta['flashBytes'],ram=meta['staticRamBytes']))
    (WORK/'verified.json').write_bytes((json.dumps(rows,indent=2)+'\n').encode())
    print('Verified',len(rows),'images')


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        linked()
    else:
        unittest.main()
