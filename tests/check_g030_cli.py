"""Verify the frozen G030 command routes, actual options and executed ARM code."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
REV = '681527293c03b2d398847ad9b76978cf1afdfc40'
COMPILER = '7306e36814b484d9808530f5287f2732fbd06135f295f55740d2fd076a260f06'
WORK = ROOT/'build/cli-1351'
CPU = 'STM32G030F6'
NAME = 'ProfileProbe'
AUDIT = """
import json, runpy, sys, shlex
from pathlib import Path
trace = Path(sys.argv[1])
sys.argv = sys.argv[2:]
def record(event, args):
    if event != 'subprocess.Popen':
        return
    argv = shlex.split(args[1], posix=False) if isinstance(args[1], str) else args[1]
    if Path(str(argv[0]).strip('"')).name.lower() == 'ppcrossarm.exe':
        with trace.open('a') as log:
            print(json.dumps([str(i).strip('"') for i in argv]), file=log)
sys.addaudithook(record)
runpy.run_path(sys.argv[0], run_name='__main__')
"""


def prepare(dest, compiler):
    sys.path.insert(0, str(ROOT/'fpc-arm'))
    import build_embedded_eabi as builder
    builder.export(ROOT, REV, ['apc.py', 'compat', 'upstream.lock.json', 'vscode-arm-pascal/backend',
                               'fpc-arm/board', 'tests/arm_emulator.py'], dest)
    source = dest/'fpc-arm/source'
    commit = json.loads((dest/'upstream.lock.json').read_bytes())['fpc']['commit']
    builder.export(ROOT/'fpc-arm/source', commit, ['rtl/inc', 'rtl/arm', 'rtl/embedded', 'rtl/objpas/objpas.pp'], source)
    shutil.copytree(ROOT/'tmp/testdeps/unicorn', dest/'tmp/testdeps/unicorn', ignore=shutil.ignore_patterns('__pycache__'))
    (source/'compiler').mkdir()
    exe = source/'compiler/ppcrossarm.exe'
    shutil.copyfile(compiler, exe)
    assert sha256(exe.read_bytes()).hexdigest() == COMPILER
    sys.path[:0] = [str(dest), str(dest/'tests')]
    return fixture(dest)


def fixture(dest):
    base = dest/'Probe Files'
    base.mkdir()
    project = base/(NAME+'.mppar')
    project.write_bytes(b'[DEVICE]\r\nName=STM32G030F6\r\nClock=16000000\r\n[FILES]\r\nFile0=ProfileProbe.mpas\r\nFile1=Calcs.mpas\r\n')
    (base/'ProfileProbe.mpas').write_bytes(b"""program ProfileProbe;
uses Calcs;
var Results: array[0..4] of DWord;
begin
  Results[0] := Tiny(11);
  Results[1] := Tiny(17);
  Results[2] := Outer(5);
  Results[3] := Outer(100);
  Results[4] := $600D1351;
  while true do;
end.
""".replace(b'\n', b'\r\n'))
    (base/'Calcs.mpas').write_bytes(b"""unit Calcs;
interface
function Tiny(X: DWord): DWord;
function Outer(X: DWord): DWord;
implementation
function Tiny(X: DWord): DWord;
begin
  Result := X + 3;
end;
function Outer(X: DWord): DWord;
begin
  Result := Tiny(X) * 3;
end;
end.
""".replace(b'\n', b'\r\n'))
    return project


def invoke(dest, tag, args, error=None, *, reuse=False):
    out = dest/'build'/('shared' if reuse else tag)
    trace = dest/(tag+'.jsonl')
    cmd = [sys.executable, '-B', '-c', AUDIT, trace, 'apc.py', args[0], '--output', out, *args[1:]]
    p = subprocess.run(cmd, cwd=dest, capture_output=True, timeout=100)
    (dest/(tag+'.log')).write_bytes(p.stdout+p.stderr)
    print(tag, p.returncode, flush=True)
    if error:
        assert p.returncode and error.encode() in p.stdout+p.stderr and b'Traceback' not in p.stderr, p.stderr[-700:]
        assert not trace.exists() and not (out/'build-result.json').exists()
        assert not any((out/(NAME+ext)).exists() for ext in ('.elf', '.bin', '.hex'))
        return
    assert not p.returncode, (p.stdout+p.stderr)[-900:]
    return out, [json.loads(line) for line in trace.read_text().splitlines()]


def execute(out, profile, *, eabi=False):
    from arm_emulator import execute_target
    from compat.targets import get_target
    from unicorn import Uc, UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_R0

    asm = (out/(NAME+'.disasm.txt')).read_text()
    entries = {}
    for symbol in ('TINY', 'OUTER'):
        label = '<CALCS_$$_'+symbol+'$LONGWORD$$LONGWORD>'
        pc, = [int(line.split()[0], 16) for line in asm.splitlines() if line.endswith(label+':')]
        entries[pc] = symbol
        body = asm.split(label+':')[1].split('\n\n')[0]
        assert '\tpush\t{lr}' in body and '\tpop\t{pc}' in body
        if eabi:
            adjustment = 12 if profile=='debug' else (4 if symbol=='OUTER' else 0)
            for op in ('sub','add'):
                if adjustment:
                    assert f'\t{op}\tsp, #{adjustment}\n' in body
                else:
                    assert f'\t{op}\tsp,' not in body
        else:
            assert ('\tsub\tsp, #8' in body) == (profile == 'debug')
        assert sum('\tbl\t' in line and label in line for line in asm.splitlines()) == (3 if symbol == 'TINY' else 2)

    original = Uc.emu_start
    active, completed = [], []

    def step(uc, pc, size, user):
        if active and pc == active[-1][1]:
            name, ret, sp, arg = active.pop()
            assert uc.reg_read(UC_ARM_REG_SP) == sp
            value = uc.reg_read(UC_ARM_REG_R0)
            assert value == (arg+3)*(3 if name == 'OUTER' else 1)
            completed.append((name, arg, value, sp % 8))
        if pc in entries:
            lr = uc.reg_read(UC_ARM_REG_LR)
            assert lr & 1
            active.append((entries[pc], lr-1, uc.reg_read(UC_ARM_REG_SP), uc.reg_read(UC_ARM_REG_R0)))

    def start(uc, *args, **kwargs):
        uc.hook_add(UC_HOOK_CODE, step)
        return original(uc, *args, **kwargs)

    with patch.object(Uc, 'emu_start', start):
        values, stats = execute_target(out, NAME, 4, 0x600D1351, get_target(CPU))
    assert not active and [v[:2] for v in completed] == [
        ('TINY', 11), ('TINY', 17), ('TINY', 5), ('OUTER', 5), ('TINY', 100), ('OUTER', 100)]
    assert [v[3] for v in completed] == ([0]*6 if eabi else [4, 4, 0, 4, 0, 4]), completed
    assert values == [14, 20, 24, 309] and not stats['mmio']
    return dict(results=values, returns=completed, **stats)


def inspect(out, calls, profile, source):
    meta = json.loads((out/'build-result.json').read_bytes())
    binary = (out/(NAME+'.bin')).read_bytes()
    assert meta['status'] == 'passed' and meta['profile'] == profile
    assert meta['target'] == CPU and meta['fpu'] == 'SOFT' and meta['rtlProfile'] == 'compact'
    assert meta['compilerSha256'] == meta['rtlCompilerSha256'] == COMPILER
    assert meta['sha256'] == sha256(binary).hexdigest() and meta['flashBytes'] == len(binary)
    if source:
        info = meta['mparmInvocation']
        assert info['effectiveProfile'] == profile and info['profileSource'] == source
    else:
        assert 'mparmInvocation' not in meta
    board, app = [args for args in calls if '-B' in args]
    assert Path(board[-1]).name == 'stm32g030.pp' and '-Ur' in board
    assert Path(app[-1]).name == NAME+'.pas' and '-Wp'+CPU in app
    assert Path(app[-1]).parent.parent == out
    expected = '-FE.' if any(c.isspace() for c in str(out)) else '-FE'+str(out/'.g0-stage')
    assert expected in app
    for args in (board, app):
        assert Path(args[0]) == Path(meta['compilerPath'])
        assert {'-n', '-Tembedded', '-CpARMV6M', '-g', '-gw2'}.issubset(args)
        assert not any(a.startswith(('-Ca', '-Cf')) for a in args)
        opts = [a for a in args if a.startswith('-O')]
        assert opts == meta['optimizationFlags'] == (['-O-'] if profile == 'debug' else ['-O2'])
    tool, = [Path(arg[3:])/'arm-none-eabi-readelf.exe' for arg in app if arg.startswith('-FD')]
    elf = subprocess.check_output([tool, '-h', '-A', out/(NAME+'.elf')], text=True, timeout=15)
    (out/'attributes.txt').write_text(elf)
    for expected in ('Version5 EABI, soft-float ABI', 'Tag_CPU_name: "Cortex-M0+"',
                     'Tag_CPU_arch: v6S-M', 'Tag_THUMB_ISA_use: Thumb-1'):
        assert expected in elf, elf
    execution = execute(out, profile)
    return dict(profile=profile, profileSource=source, options=opts, sha256=meta['sha256'],
                flash=len(binary), ram=meta['staticRamBytes'], **execution)


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser()
    parser.add_argument('--compiler', type=Path, required=True)
    opts = parser.parse_args()
    WORK.mkdir(exist_ok=True, parents=True)
    dest = Path(tempfile.mkdtemp(prefix='r-', dir=WORK))/'src'
    print(dest, flush=True)
    project = prepare(dest, opts.compiler)

    def legacy(*flags, options=()):
        return ['mparm', *options, '--', '-MSF', '-p'+CPU, '-fo16', '-N'+str(project), *flags,
                'ProfileProbe.mpas', 'Calcs.mpas']

    rows = {}
    images = {}
    for tag, profile, source, cmd in (
        ('plain-debug', 'debug', None, ['build', project, '--profile', 'debug']),
        ('plain-release', 'release', None, ['build', project, '--profile', 'release']),
        ('auto-dbg', 'debug', '-DBG', legacy('-DBG')),
        ('auto-default', 'release', 'default', legacy()),
        ('force-debug', 'debug', '--profile', legacy(options=['--profile', 'debug', '--fpu', 'soft'])),
        ('force-release', 'release', '--profile', legacy('-DBG', options=['--profile', 'release'])),
        ('switch-1', 'debug', '-DBG', legacy('-DBG')),
        ('switch-2', 'release', None, ['build', project, '--profile', 'release']),
        ('switch-3', 'debug', '--profile', legacy(options=['--profile', 'debug']))):
        out, calls = invoke(dest, tag, cmd, reuse=tag.startswith('switch-'))
        rows[tag] = inspect(out, calls, profile, source)
        data = (out/(NAME+'.bin')).read_bytes()
        assert images.setdefault(profile, data) == data
    assert images['debug'] != images['release']
    errors = {}
    for tag, options, code in (
        ('size', ['--profile', 'release', '--optimize-size'], 'OPT001'),
        ('fpu', ['--fpu', 'hardware'], 'TARGET003')):
        for route, cmd in (('build', ['build', project, *options]), ('mparm', legacy(options=options))):
            key = route+'-'+tag
            invoke(dest, key, cmd, code)
            errors[key] = code
    invoke(dest, 'strict', legacy('-UICD'), 'MPARM001')
    errors['strict'] = 'MPARM001'
    summary = dict(revision=REV, compiler=COMPILER, rows=rows, rejected=errors)
    (dest.parent/'summary.json').write_text(json.dumps(summary, indent=2)+'\n', encoding='utf-8')
    print('PASS', len(rows), 'executed,', len(errors), 'rejected')


if __name__ == '__main__':
    main()
