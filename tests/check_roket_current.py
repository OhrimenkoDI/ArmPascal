"""Build the verified December 11 snapshot, without accessing the original or hardware."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT/'build/roket-1511/source'
MANIFEST = 'e853571482320aef4855f37433f387f0ba5dc2b0e458aecd0cee4a12a3e2cae1'


def verify():
    data = (BASE/'corpus-manifest.json').read_bytes()
    if hashlib.sha256(data).hexdigest() != MANIFEST:
        raise ValueError('Snapshot manifest changed')
    expected = {'corpus-manifest.json'}
    for info in json.loads(data)['files']:
        path = BASE/info['path']
        if not path.resolve().is_relative_to(BASE.resolve()) or hashlib.sha256(path.read_bytes()).hexdigest() != info['sha256']:
            raise ValueError('Changed input '+info['path'])
        expected.add(info['path'])
    if {p.relative_to(BASE).as_posix() for p in BASE.rglob('*') if p.is_file()} != expected:
        raise ValueError('Unexpected snapshot contents')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', choices=('debug', 'release', 'both'), default='both')
    opt = parser.parse_args()
    verify()
    root = Path(tempfile.mkdtemp(prefix='full-', dir=BASE.parent))
    print(root, flush=True)
    args = [sys.executable, '-B', 'apc.py', 'build', str(BASE/'RoketPas.mppar')]
    for unit in ('ControlRC/uPilotRC', 'uParameterRecords', 'uParameterRead', 'uControlParameters'):
        args += ['--unit', str(BASE/(unit+'.mpas'))]
    for fix in ('h743-legacy-clock-startup h743-legacy-double-types h743-legacy-libproc-math '
                'h743-legacy-dmamux-clock roket-edf-scale-literals roket-i2c4-bdma-buffers '
                'roket-d2-dma-buffers roket-sd-idma-buffer roket-edf-log-buffer h743-quaternion-constref').split():
        args += ['--fix', fix]
    for lib in ('clock-hse25-h743 clock-registers-h7 delay-hse25-h7 uart-dma-registers-h7 '
                'i2c-registers-h7 nvic-h743 gpio-h7 timer-registers-h7 uart-init-h743 legacy-atan2-h743 '
                'spi1-h743 i2c-init-h743 exti-registers-h743 sdmmc-registers-h743 flash-registers-h743 bit-ops-h743').split():
        args += ['--library', lib]
    failed = False
    for mode in (('debug', 'release') if opt.profile == 'both' else [opt.profile]):
        command = [*args, '--profile', mode, '--output', str(root/mode)]
        (root/(mode+'.json')).write_text(json.dumps(command, indent=2))
        result = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
        (root/(mode+'.log')).write_bytes(result.stdout)
        print(mode, result.returncode, result.stdout[-500:], flush=True)
        failed |= result.returncode != 0
        verify()
    return int(failed)


if __name__ == '__main__':
    sys.exit(main())
