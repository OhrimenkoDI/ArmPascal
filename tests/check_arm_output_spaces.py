"""Check the shared ARM backend's image directory and both objcopy conversions."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests')]
import check_g030_cli as sample
from arm_emulator import execute_target
from compat.targets import get_target

WORK = ROOT/'build/cli-1431'
TARGETS = ('STM32F401CC', 'STM32F401RC', 'STM32H743VI')
# Observe the files left by FPC just before the adapter starts its own conversion.
AUDIT = """
from hashlib import sha256
import json, runpy, shlex, sys
from pathlib import Path
trace = Path(sys.argv[1])
sys.argv = sys.argv[2:]
def record(event, args):
    if event != 'subprocess.Popen':
        return
    argv = shlex.split(args[1], posix=False) if isinstance(args[1], str) else args[1]
    command = [str(v).strip('"') for v in argv]
    tool = Path(command[0]).name.lower()
    if tool == 'ppcrossarm.exe' and '-B' in command:
        data = dict(kind='compile', args=command, cwd=str(args[2]))
    elif tool == 'arm-none-eabi-objcopy.exe':
        cwd = Path(args[2])
        image = cwd/command[-2]
        hashes = {ext:sha256(image.with_suffix(ext).read_bytes()).hexdigest() for ext in ('.elf','.bin','.hex')}
        data = dict(kind='convert', args=command, cwd=str(cwd), hashes=hashes)
    else:
        return
    with trace.open('a') as log:
        print(json.dumps(data), file=log)
sys.addaudithook(record)
runpy.run_path(sys.argv[0], run_name='__main__')
"""


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def inspect(out, target, profile, events):
    marker = json.loads((out/'build-result.json').read_bytes())
    assert marker['status'] == 'passed' and marker['target'] == target.name and marker['profile'] == profile
    assert Path(marker['elf']) == out/(sample.NAME+'.elf')
    assert [row['kind'] for row in events] == ['compile', 'compile', 'convert', 'convert']
    assert all(Path(row['cwd']) == out for row in events)
    expected = '-FE.' if any(c.isspace() for c in str(out)) else '-FE'+str(out)
    for row in events[:2]:
        args = row['args']
        assert [x for x in args if x.startswith('-FE')] == [expected]
        assert all(key+str(out) in args for key in ('-Fu', '-Fo', '-FU'))
        assert '-Cp'+target.arch in args and '-Cf'+target.hardware_fpu in args
    assert [row['args'][2] for row in events[2:]] == ['binary', 'ihex']
    hashes = {ext:digest(out/(sample.NAME+ext)) for ext in ('.elf', '.bin', '.hex')}
    assert hashes == events[2]['hashes'] == events[3]['hashes']
    assert marker['sha256'] == hashes['.bin']
    subprocess.run([events[2]['args'][0], '-I', 'ihex', '-O', 'binary', sample.NAME+'.hex', 'decoded.bin'],
                   cwd=out, check=True, timeout=30)
    assert digest(out/'decoded.bin') == marker['sha256']
    attrs = (out/(sample.NAME+'.attributes.txt')).read_text()
    assert 'Tag_CPU_arch: v7E-M' in attrs and 'Tag_THUMB_ISA_use: Thumb-2' in attrs
    disasm = (out/(sample.NAME+'.disasm.txt')).read_text()
    for symbol, count in (('TINY', 3), ('OUTER', 2)):
        assert len(re.findall(r'\bbl\s+\w+ <CALCS_\$\$_'+symbol+r'\$LONGWORD\$\$LONGWORD>', disasm)) == count
    values, stats = execute_target(out, sample.NAME, 4, 0x600D1351, target)
    assert values == [14, 20, 24, 309] and not stats['mmio']
    return dict(bin=hashes['.bin'], hex=hashes['.hex'], flash=marker['flashBytes'], ram=marker['staticRamBytes'],
                compiler=marker['compilerSha256'], relative=expected == '-FE.', values=values, **stats)


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--before', action='store_true', help='Expect objcopy failures on the unmodified backend')
    args = parser.parse_args()
    WORK.mkdir(exist_ok=True, parents=True)
    job = Path(tempfile.mkdtemp(prefix='spaces-', dir=WORK))
    print(job, flush=True)
    fixture = sample.fixture(job)
    rows = []
    for cpu in TARGETS:
        target = get_target(cpu)
        project = fixture.with_name(cpu+'.mppar')
        project.write_bytes(fixture.read_bytes().replace(sample.CPU.encode(), cpu.encode()))
        for profile in ('debug', 'release'):
            reference = None
            for mode in ('plain', 'parent', 'leaf'):
                tag = '-'.join([cpu, profile, mode])
                base = job/cpu/profile
                out = {'plain':base/'plain', 'parent':base/'image folder'/'test', 'leaf':base/'result folder'}[mode]
                if mode == 'leaf':
                    argv = ['mparm', '--output', out, '--profile', profile, '--', '-MSF', '-p'+cpu,
                            '-N'+str(project), 'ProfileProbe.mpas', 'Calcs.mpas']
                else:
                    argv = ['build', project, '--profile', profile, '--output', out]
                trace = job/(tag+'.jsonl')
                cmd = [sys.executable, '-B', '-c', AUDIT, trace, 'apc.py', *argv]
                p = subprocess.run(cmd, cwd=ROOT, capture_output=True, timeout=120)
                (job/(tag+'.log')).write_bytes(p.stdout+p.stderr)
                print(tag, p.returncode, flush=True)
                events = [json.loads(line) for line in trace.read_text().splitlines()]
                if args.before and any(c.isspace() for c in str(out)):
                    log = (out/'build.log').read_text(encoding='utf-8')
                    assert p.returncode == 1 and 'Usage:' in log and 'objcopy' in log
                    assert [row['kind'] for row in events] == ['compile', 'compile']
                    assert all('-FE'+str(out) in row['args'] for row in events)
                    assert (out/(sample.NAME+'.elf')).exists() and not (out/'build-result.json').exists()
                    assert not any((out/(sample.NAME+ext)).exists() for ext in ('.hex', '.bin'))
                    rows.append(dict(tag=tag, error='FPC objcopy'))
                    continue
                assert not p.returncode, p.stderr[-700:]
                row = inspect(out, target, profile, events)
                binary = (out/(sample.NAME+'.bin')).read_bytes()
                if reference is None:
                    reference = binary
                assert binary == reference
                rows.append(dict(tag=tag, **row))
    report = dict(backend=digest(ROOT/'compat/armbuild.py'), hardwareTested=False, rows=rows)
    (job/'verified.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
