"""G030 EABI runtime copy, strict rejection and emitted-code checks on a Git export."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import check_mparm_g030_relocation as support

ROOT = support.ROOT
REV = '1d91f1bb10cc2808c30bcb95d7eb3653a88bc779'
WORK = ROOT/'build/cli-1451'
UTILITY = Path('fpc-arm/copy_g030_rtl.py')


def files(folder):
    return {p.name:support.digest(p) for p in folder.iterdir()}


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pair', required=True, action='append', type=Path, nargs=2, metavar=('EXE','RTL'))
    options = parser.parse_args()
    pairs = [(exe.resolve(), rtl.resolve()) for exe, rtl in options.pair]
    WORK.mkdir(exist_ok=True, parents=True)
    job = Path(tempfile.mkdtemp(prefix='check-', dir=WORK)).resolve()
    print(job, flush=True)
    src = job/'Git export'
    support.export(ROOT, REV, src, ['apc.py','compat','upstream.lock.json','vscode-arm-pascal/backend',
                                   'fpc-arm/board','fpc-arm/build_embedded_eabi.py','fpc-arm/build_embedded_rtl.py',
                                   'tests/check_g030_cli.py','tests/arm_emulator.py'])
    # Use the same verifier and manifest rules as the source kits.
    for rel in (UTILITY, Path('fpc-arm/build_embedded_eabi.py'), Path('fpc-arm/build_embedded_rtl.py')):
        shutil.copyfile(ROOT/rel, src/rel)
    sys.path[:0] = [str(src/'tests'), str(src), str(ROOT/'tmp/testdeps')]
    import check_g030_cli as sample
    project = sample.fixture(src)
    env = support.environment(src)
    report = dict(revision=REV, utility=support.digest(src/UTILITY), hardwareTested=False, rows=[], errors={})
    out = src/'build/one output'

    def invoke(tag, args, expected=None):
        p = subprocess.run([sys.executable, '-I', '-S', '-B', *args], cwd=src, env=env,
                           capture_output=True, timeout=90, text=True)
        (job/(tag+'.log')).write_text(p.stdout+p.stderr, encoding='utf-8')
        if expected:
            assert p.returncode and not p.stdout and expected in p.stderr and 'Traceback' not in p.stderr, (tag,p)
            report['errors'][tag] = expected
        else:
            assert not p.returncode, (tag,p.stderr[-700:])
            return Path(p.stdout.strip())

    def verify(tag, exe, rtl, error=None):
        value = invoke(tag, ['fpc-arm/build_embedded_rtl.py', '--verify', rtl, '--target', sample.CPU,
                             '--compiler', exe], error)
        if error is None:
            assert value == rtl

    def transfer(tag, exe, source, destination, error=None, extra=()):
        previous = files(source)
        existed = destination.exists()
        value = invoke(tag, [UTILITY, '--compiler', exe, '--source', source, '--output', destination, *extra], error)
        assert files(source) == previous
        if error:
            assert destination.exists() == existed
        else:
            assert value == destination and not existed
            changed = files(destination)
            assert set(previous) == set(changed)
            assert [name for name in previous if previous[name] != changed[name]] == ['compiler-args.json']
            flags = json.loads((destination/'compiler-args.json').read_bytes())
            assert flags[-1] == '-Fu'+str(destination)

    def image(tag, exe, rtl, mode):
        trace = job/(tag+'.jsonl')
        args = [sys.executable,'-B','-c',sample.AUDIT,trace,'apc.py','mparm','--g030-eabi',exe,rtl,
                '--profile',mode,'--output',out,'--','-MSF','-N',project,'-p'+sample.CPU]
        p = subprocess.run(args,cwd=src,env=env,capture_output=True,timeout=100)
        (job/(tag+'.log')).write_bytes(p.stdout+p.stderr)
        assert p.returncode == 0, (tag,p.stderr[-700:])
        data = json.loads((out/'build-result.json').read_bytes())
        assert data['status'] == 'passed' and data['abi'] == 'EABI' and data['profile'] == mode
        assert data['compilerSha256'] == data['rtlCompilerSha256'] == support.digest(exe)
        assert data['rtlFingerprint'] == json.loads((rtl/'rtl-result.json').read_bytes())['fingerprint']
        assert Path(data['rtlDirectory']) == rtl and data['sha256'] == support.digest(out/(sample.NAME+'.bin'))
        calls = [json.loads(line) for line in trace.read_text().splitlines()]
        actual = [call for call in calls if '-B' in call]
        assert [Path(call[-1]).name.lower() for call in actual] == ['stm32g030.pp','profileprobe.pas']
        for call in actual:
            assert Path(call[0]) == exe and '-Fu'+str(rtl) in call and '-FE.' in call
            assert call.count('-CaEABI') == 1 and call.count('-CfSOFT') == 1
        row = {key:data[key] for key in ('sha256','profile','flashBytes','staticRamBytes','rtlFingerprint')}
        row.update(sample.execute(out, mode, eabi=True))
        report['rows'].append(dict(tag=tag, **row))
        print(tag, row['sha256'][:12], flush=True)
        return row

    references = {}
    for i, (exe, rtl) in enumerate(pairs):
        label = 'kit'+str(i)
        original = files(rtl)
        folder = job/('Separate kit '+str(i))
        folder.mkdir()
        private = folder/exe.name
        shutil.copyfile(exe,private)
        shutil.copyfile(exe.with_name('build.json'),folder/'build.json')
        destination = folder/'Copied units'
        verify(label+'-source',exe,rtl)
        transfer(label+'-copy',private,rtl,destination)
        verify(label+'-after',private,destination)
        for mode in ('debug','release'):
            control = image(label+'-'+mode+'-source',exe,rtl,mode)
            assert control == image(label+'-'+mode+'-copy',private,destination,mode)
            assert references.setdefault(mode,control['sha256']) == control['sha256']
        assert files(rtl) == original
        # A previous copy is a valid source at its current path. Historical commands stay intact.
        repeat = folder/'Third location'
        transfer(label+'-repeat', private, destination, repeat)
        verify(label+'-repeat-verify', private, repeat)
        if i:
            continue
        bad = folder/'Rejected'
        transfer('existing',private,destination,destination,'Destination already exists')
        transfer('nested',private,destination,destination/'units','Destination inside source')
        transfer('duplicate',private,destination,bad,'Repeated option', ['--source',rtl])
        copied = folder/'Raw copy'
        shutil.copytree(destination,copied)
        verify('raw-verify',private,copied,'Modified or relocated compiler-args.json')
        transfer('raw-copy',private,copied,bad,'Modified or relocated compiler-args.json')
        for tag, filename, content, message in (
                ('arguments','compiler-args.json',b'[]','Modified or relocated compiler-args.json'),
                ('object','system.o',b'broken','artifact SHA-256 mismatch'),
                ('unit','objpas.ppu',b'broken','artifact SHA-256 mismatch'),
                ('duplicate-key','rtl-result.json',b'{"status":"passed","status":"passed"}','Duplicate manifest key'),
                ('stamp','rtl-result.json',b'{"disabledFeatures":["RESOURCES"]}','RTL compiler, ABI')):
            path = destination/filename
            saved = path.read_bytes()
            try:
                path.write_bytes(content)
                transfer(tag,private,destination,bad,message)
            finally:
                path.write_bytes(saved)
        stray = folder/'Unit with leftovers'
        transfer('stray-control',private,destination,stray)
        (stray/'extra.pp').write_bytes(b'unit extra; interface implementation end.')
        transfer('extra',private,stray,bad,'Unexpected or missing RTL files')
        for j, (other, _) in enumerate(pairs):
            if support.digest(other) != support.digest(exe):
                transfer('mixed-'+str(j),other,rtl,bad,'RTL compiler, ABI')
        wrong = folder/'Different compiler'
        wrong.mkdir()
        shutil.copyfile(private, wrong/private.name)
        shutil.copyfile(folder/'build.json', wrong/'build.json')
        (wrong/private.name).write_bytes(b'not a compiler')
        transfer('wrong-compiler', wrong/private.name, rtl, bad, 'Compiler SHA-256 mismatch')
        (wrong/'build.json').write_bytes(b'{"x":0,"x":1}')
        transfer('compiler-duplicate-key',wrong/private.name,rtl,bad,'Duplicate manifest key')
        fake = folder/'Other GNU'
        fake.mkdir()
        (fake/'arm-none-eabi-as.exe').write_bytes(b'not an assembler')
        transfer('wrong-assembler',private,rtl,bad,'RTL compiler, ABI', ['--gnu-bin',fake])
        assert files(rtl) == original
        verify('restored', private, destination)
        verify('original', exe, rtl)
    (job/'verified.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
    print(len(report['rows']), 'images,', len(report['errors']), 'expected failures')


if __name__ == '__main__':
    main()
