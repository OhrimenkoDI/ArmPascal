"""Exercise an explicit .emcl replacement reached through project units."""
from pathlib import Path
from hashlib import sha256
import json
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests')]
import test_mparm_invocation as fixture
from compat.mparm import verify_unit_links

WORK = ROOT/'build/cli-1340'
LIBRARY = '__Lib_USB_32F4xx.emcl'


def source(base, cpu, mode):
    _, legacy = fixture.probe(base)
    # Use the user's option and library spellings. The module is deliberately
    # arithmetic only. Its API has nothing in common with the vendor library.
    driver = ['--fpc-settings', '--emcl-unit', f'{LIBRARY}={base / "OwnCompute.mpas"}']
    legacy[2] = '-p'+cpu
    legacy[legacy.index('Extra.emcl')] = LIBRARY
    legacy.remove('Flags.pld')
    legacy[legacy.index('Omitted.mpas')] = 'Part6.mpas'
    project = base / 'Trace Probe.mppar'
    fixture.write(project, project.read_text().replace('STM32F401CC', cpu).replace('Omitted.mpas', 'Part6.mpas'))
    units = base/'Units with spaces'
    fixture.write(units/'Part6.mpas', 'unit Part6;\ninterface\nimplementation\nend.\n')
    for folder in ('Defs', 'Units with spaces', 'Local', 'Common'):
        place = base/folder
        # A Windows argv element after stripping the command interpreter's quotes.
        if folder == 'Units with spaces':
            index = legacy.index('-sp')
            legacy[index:index+2] = ['-SP'+str(place)+'\\']
        else:
            index = next(i for i, v in enumerate(legacy) if str(place) in v)
            legacy[index] = '-SP'+str(place)+'\\'
    fixture.write(units/'Part2.mpas', """unit Part2;
interface
uses OwnCompute;
function ViaSecond(X:DWord):DWord;
implementation
function ViaSecond(X:DWord):DWord;
begin Result:=Scale(X)+1; end;
end.
""")
    fixture.write(units/'Part1.mpas', """unit Part1;
interface
uses Part2;
function ViaFirst(X:DWord):DWord;
implementation
function ViaFirst(X:DWord):DWord;
begin Result:=ViaSecond(X)+2; end;
end.
""")
    expression = {'chain':'ViaFirst(X)', 'direct':'Scale(X)', 'unused':'X+9'}[mode]
    fixture.write(base/'TraceProbe.mpas', """program TraceProbe;
uses Part1,Part2,Part3,Part4,Part5,Part6,OwnCompute;
var Results: array[0..2] of DWord;
begin
  Results[0] := %s;
  Results[1] := %s;
  Results[2] := $600D0095;
  while True do;
end.
""" % (expression.replace('X','11'), expression.replace('X','17')))
    return driver, legacy

def execute(out, cpu, mode):
    from unittest.mock import patch
    from arm_emulator import execute_target
    from compat.targets import get_target
    from unicorn import Uc, UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0
    data = json.loads((out/'build-result.json').read_bytes())
    info = data['mparmInvocation']
    row, = info['vendorUnits']
    assert row['library'] == LIBRARY and row['unit'] == 'OwnCompute'
    assert row['sha256'] == sha256(Path(row['source']).read_bytes()).hexdigest()
    assert info['vendorOptionsOmitted'] == ['-UICD']
    assert info['vendorLibrariesReplaced'] == fixture.LIBS
    assert len(info['positionalSources']) == 7 and len(data['legacyProject']['searchPaths']) == 4
    assert 'hw_debug' not in data['preprocessing']['flags']
    assert info['clockOptionHz'] == 84_000_000 and data['target'] == cpu
    assert sha256((out/'TraceProbe.bin').read_bytes()).hexdigest() == data['sha256']
    target, = row['linkedCalls']
    assert target == 'OWNCOMPUTE_$$_SCALE$LONGWORD$$LONGWORD'
    if mode == 'chain':
        path, = row['linkedCallPaths']
        assert path[0].upper() in ('MAIN', 'PASCALMAIN')
        assert path[1:] == ['PART1_$$_VIAFIRST$LONGWORD$$LONGWORD',
                            'PART2_$$_VIASECOND$LONGWORD$$LONGWORD', target]
    else:
        assert 'linkedCallPaths' not in row
        path = [None, target]
    code = (out/'TraceProbe.disasm.txt').read_text('ascii')
    addresses = {}
    for symbol in path[1:]:
        match = re.search(r'^(\w+) <'+re.escape(symbol)+r'>:', code, re.M)
        assert match, symbol
        addresses[int(match[1], 16)] = symbol
    observed = []
    emu_start = Uc.emu_start

    def observe(uc, pc, size, data):
        observed.append((addresses[pc], uc.reg_read(UC_ARM_REG_R0)))

    def start(uc, *args, **kwargs):
        for addr in addresses:
            uc.hook_add(UC_HOOK_CODE, observe, begin=addr, end=addr)
        return emu_start(uc, *args, **kwargs)

    with patch.object(Uc, 'emu_start', start):
        values, _ = execute_target(out, 'TraceProbe', 2, 0x600D0095, get_target(cpu))
    assert observed == [(symbol, x) for x in (11, 17) for symbol in path[1:]], observed
    assert values == ([36, 54] if mode == 'chain' else [33, 51]), values
    return dict(bin=data['sha256'], flash=data['flashBytes'], ram=data['staticRamBytes'],
                values=values, entries=observed, compiler=data['compilerSha256'],
                listing=sha256(code.encode()).hexdigest(), invocation=info)


def check_linked():
    if not __debug__:
        raise RuntimeError('Assertions required')
    WORK.mkdir(exist_ok=True, parents=True)
    job = Path(tempfile.mkdtemp(prefix='links-', dir=WORK))
    print(job, flush=True)
    rows = {}
    for cpu in ('STM32F401CC', 'STM32F401RC'):
        for profile in ('debug', 'release'):
            for mode in ('chain', 'direct', 'unused'):
                name = '-'.join((cpu, profile, mode))
                driver, legacy = source(job/'inputs'/name, cpu, mode)
                if profile == 'release':
                    driver.extend(['--profile', profile])
                out = job/'images'/name
                args = [*driver,'--',*legacy]
                result = fixture.run_cli(out, args)
                assert all(message in result.stderr for message in (b'MPARM002:', b'MPARM003:', b'MPARM005:'))
                if mode == 'unused':
                    assert result.returncode == 1 and b'No direct program call' in result.stderr, result.stderr
                    assert not (out/'build-result.json').exists() and b'BUILD OK' not in result.stdout
                    for ext in ('bin','elf','hex'):
                        assert not (out/f'TraceProbe.{ext}').exists()
                        assert len(list(out.glob(f'TraceProbe.{ext}.*.invalid'))) == 1
                    continue
                assert result.returncode == 0, (result.stderr, result.stdout)
                first = execute(out, cpu, mode)
                info = first['invocation']
                assert info['effectiveProfile'] == profile
                assert info['profileSource'] == ('-DBG' if profile == 'debug' else '--profile')
                second = job/'replay'/name
                result = fixture.run_cli(second, fixture.replay_args(info), cwd=job)
                assert result.returncode == 0, result.stderr
                assert first == execute(second, cpu, mode)
                print(name, first['bin'], first['values'], flush=True)
                rows[name] = first
                if mode == 'chain':
                    for label, opts, error in (
                        ('strict', [], b'-UICD requires --fpc-settings'),
                        ('unmapped', ['--fpc-settings'], b'No project migration rule for vendor library')):
                        result = fixture.run_cli(second, [*opts, '--', *legacy])
                        assert result.returncode == 1 and error in result.stderr, (label, result.stderr)
                        assert not (second/'build-result.json').exists()
    (job/'verified.json').write_bytes((json.dumps(rows, indent=2)+'\n').encode())


class CallChainTests(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.files = [base/(name+'.mpas') for name in ('TraceProbe', 'Part1', 'Part2', 'OwnCompute')]
        self.translated = []
        for i, file in enumerate(self.files):
            kind = 'unit' if i else 'program'
            text = f'{kind} {file.stem};\r\n'
            file.write_bytes(text.encode())
            self.translated.append((file, text, {'kind':kind, 'unit':file.stem}))
        self.rule = dict(library=LIBRARY, source=str(self.files[-1]), unit='OwnCompute',
                         sha256=sha256(self.files[-1].read_bytes()).hexdigest())
        self.asm = """08000000 <main>:
 8000000: f000 f802 bl 8000008 <PART1_$$_FIRST>
08000008 <PART1_$$_FIRST>:
 8000008: f000 f802 bl 8000010 <PART2_$$_SECOND>
08000010 <PART2_$$_SECOND>:
 8000010: f000 f802 bl 8000018 <OWNCOMPUTE_$$_SCALE>
08000018 <OWNCOMPUTE_$$_SCALE>:
 8000018: 4770      bx lr
"""
        self.path = ['main','PART1_$$_FIRST','PART2_$$_SECOND','OWNCOMPUTE_$$_SCALE']

    def verify(self, text):
        verify_unit_links([self.rule], self.files, self.translated, text)

    def test_exact_address_chain(self):
        self.verify(self.asm)
        self.assertEqual(self.rule['linkedCallPaths'], [self.path])
        self.assertEqual(self.rule['linkedCalls'], [self.path[-1]])

    def test_internal_calls_are_not_exported_entries(self):
        text = self.asm+' 800001a: f000 f801 bl 8000020 <OWNCOMPUTE_$$_LOCAL>\n08000020 <OWNCOMPUTE_$$_LOCAL>:\n'
        self.verify(text)
        self.assertEqual(self.rule['linkedCallPaths'], [self.path])
        self.assertEqual(self.rule['linkedCalls'], [self.path[-1]])

    def test_program_helper_and_cycles(self):
        text = self.asm.replace('PART1_$$_FIRST', 'P$TRACEPROBE_$$_HELP')
        text = text.replace('08000018 <', ' 8000014: f7ff fff8 bl 8000008 <P$TRACEPROBE_$$_HELP>\n08000018 <')
        self.verify(text)
        self.assertEqual(self.rule['linkedCallPaths'], [['main','P$TRACEPROBE_$$_HELP',*self.path[2:]]])

    def test_direct_evidence_preserved(self):
        self.verify(self.asm)
        self.verify(self.asm.replace('08000008 <', ' 8000004: f000 f808 bl 8000018 <OWNCOMPUTE_$$_SCALE>\n08000008 <'))
        self.assertEqual(self.rule['linkedCalls'], [self.path[-1]])
        self.assertNotIn('linkedCallPaths', self.rule)

    def test_unknown_module_or_unreachable_chain(self):
        for text in (self.asm.replace('PART1_', 'PART10_'), self.asm.replace('PART2_', 'SYSTEM_'),
                     self.asm.replace('main','UNRELATED'), self.asm.replace('bl 8000008', 'b 8000008'),
                     self.asm.replace('bl 8000010', 'blx r3 @ 8000010')):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, 'No direct program call'):
                self.verify(text)

    def test_entry_address_mismatch_and_offset(self):
        for text in (self.asm.replace('bl 8000008', 'bl 800000a'),
                     self.asm.replace('bl 8000018', 'bl 800001a'),
                     self.asm.replace('OWNCOMPUTE_$$_SCALE>', 'OWNCOMPUTE_$$_SCALE+0x2>', 1),
                     self.asm.replace('08000018 <OWNCOMPUTE_$$_SCALE>:', ''),
                     self.asm+'08000020 <PART2_$$_SECOND>:\n'):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, 'No direct program call'):
                self.verify(text)

    def test_unit_source_still_checked(self):
        self.files[-1].write_bytes(b'unit OwnCompute; implementation end.\r\n')
        with self.assertRaisesRegex(ValueError, 'source mismatch'):
            self.verify(self.asm)


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        check_linked()
    else:
        unittest.main()
