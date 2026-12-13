"""Locate the first unsupported operations on the frozen F401 project. Never run its images."""
from contextlib import redirect_stdout, redirect_stderr
from hashlib import sha256
from io import StringIO
from pathlib import Path
import sys
import json
import re
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests')]
import apc
from build_servo_f401_usb import SERVO, LIBRARIES, USB_UNITS, verify_snapshot
from compat.project import read_project


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    snapshot = verify_snapshot(SERVO)
    project = SERVO/'ServoEEPROM.mppar'
    assert sha256(project.read_bytes()).hexdigest() == 'ab19f045b00472e38ecef7cc808e9f8eb4e71615659b2ba14fa5887043735ff3'
    manifest = read_project(project)
    assert all((SERVO/path).resolve().is_relative_to(ROOT) for path in [*manifest['files'], *manifest['paths']])
    work = ROOT/'build/cli-1411'
    work.mkdir(parents=True, exist_ok=True)
    job = Path(tempfile.mkdtemp(prefix='servo-', dir=work))
    # Preserve the shape and order of the four -SP operands without opening original directories.
    search = [job/'Defs', job/'Uses/ST M4', SERVO, job/'Timer']
    for path in search:
        if path != SERVO:
            path.mkdir(parents=True)
    flags = '-MSF -DBG -pSTM32F401CC -UICD -LHF -BIN -Y -DL -SSA -RA -O11111114 -fo84'.split()
    libraries = ['__Lib_'+s+'.emcl' for s in (
        'Math MathDouble Delays System_4XX GPIO_32F401x_Defs GPIO_32F4x1 String Conversions '
        'Trigon Button I2C_32F4x1_123 UART_126 USB_32F4xx').split()]
    legacy = [*flags, '-N'+str(project), *('-SP'+str(p)+'\\' for p in search), *libraries, *manifest['files']]
    units = [SERVO/'uMCUConfig.mpas', *(ROOT/'libraries/usb'/(name+'.mpas') for name in USB_UNITS)]
    own = ['--fpc-settings', '--exclude-unit', units[-1].name, '--emcl-unit', libraries[-1]+'='+str(units[-1])]
    extra = [*own, *('--unit='+str(p) for p in units[:-1]), *('--library='+s for s in LIBRARIES)]
    flash = ['uFlash.mpas('+loc+') Error:' for loc in ('133,23', '213,10', '245,12')]
    for name, options, expected in (
            ('strict', [], ['MPARM001: -UICD requires --fpc-settings']),
            ('settings', ['--fpc-settings'], ['MPARM001: No project migration rule for vendor library '+libraries[-1]]),
            ('own', own, ['MPARM005:', 'FEIF4_DMA1_HISR_bit']),
            ('debug', extra, flash), ('release', [*extra, '--profile', 'release'], flash)):
        out = job/name
        err = StringIO()
        with redirect_stderr(err), redirect_stdout(StringIO()):
            status = apc.main(['mparm', '--output', str(out), *options, '--', *legacy])
        text = err.getvalue()
        (job/(name+'.log')).write_text(text, encoding='utf-8')
        assert status == 1 and all(token in text for token in expected), text[-1300:]
        if expected is flash:
            assert text.count(' Error:') == 3 and 'LongWord' in text and 'PLongWord' in text
        assert not (out/'build-result.json').exists()
        assert not any((out/('ServoEEPROM'+suffix)).exists() for suffix in ('.elf', '.bin', '.hex'))
        print(name, expected)
    if sys.argv[1:] == ['--with-fix']:
        names = ('USBOTGCDCInit', 'USBOTGCDCProcess', 'USBOTGCDCAvailable',
                 'USBOTGCDCReadByte', 'USBOTGCDCConfigured', 'SendBufUSBOTGCDC')
        for profile in ('debug', 'release'):
            out = job/('fixed-'+profile)
            err = StringIO()
            args = ['mparm', '--output', str(out), '--profile', profile, '--fix', 'servo-flash-addresses',
                    *extra, '--', *legacy]
            with redirect_stderr(err), redirect_stdout(StringIO()):
                status = apc.main(args)
            assert not status and 'MPARM005:' in err.getvalue(), err.getvalue()[-1400:]
            data = json.loads((out/'build-result.json').read_bytes())
            assert data['target'] == 'STM32F401CC' and data['profile'] == profile
            assert Path(data['legacyProject']['path']) == project
            assert data['legacyProject']['additionalSources'] == list(map(str, units))
            assert data['sha256'] == sha256((out/'ServoEEPROM.bin').read_bytes()).hexdigest()
            listing = (out/'ServoEEPROM.disasm.txt').read_text('ascii')
            for name in names:
                assert re.search(r'\bbl\s+\w+ <UUSBOTGCDC401_\$\$_'+name.upper()+r'(?:\$[^>]*)?>', listing), name
            print(profile, data['flashBytes'], data['staticRamBytes'], data['sha256'])
    assert snapshot == verify_snapshot(SERVO)
    print(job)


if __name__ == '__main__':
    main()
