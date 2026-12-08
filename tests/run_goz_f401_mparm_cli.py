"""Verify the mPARM-shaped driver with the real GozStend build command."""

from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys

import apc
import build_goz_f401_native_debug as native
from compat.project import read_project
from compat.targets import TARGETS
import run_dma_config as config
import run_record_layout as layout
import run_goz_f401_adxl_init as adxl
import run_goz_f401_project_cli as manifest_cli
import run_goz_f401_soft_i2c as goz
from run_systick_legacy import sha


ROOT = apc.ROOT
WORK = ROOT/'build/goz-f401-mparm-cli'
LIBRARY_ARGS = manifest_cli.LIBRARY_ARGS
MANIFEST = goz.SNAPSHOT/'F401.mppar'


def run_driver(name, legacy, *options, error=None):
    output = WORK/name
    argv = [sys.executable, str(ROOT/'apc.py'), 'mparm', '--output', str(output), *options, '--', *legacy]
    process = subprocess.run(argv, cwd=ROOT, capture_output=True, timeout=90)
    log = (process.stdout + process.stderr).decode('utf-8', errors='replace')
    (WORK/f'{name}.log').write_text(log, encoding='utf-8')
    marker = output/'build-result.json'
    if error is not None:
        assert process.returncode == 1 and error in log and not marker.exists(), (name, log)
        return {'case': name, 'diagnostic': next(line for line in log.splitlines() if error in line)}
    assert process.returncode == 0 and marker.exists(), (name, log)
    result = json.loads(marker.read_bytes())
    return output, result, log


def positional_pld():
    base = WORK/'project with spaces'
    flags = config.write(base/'search path'/'flags.pld', 'MPARM_TEST\n')
    source = config.write(base/'MparmFlags.mpas', '''program MparmFlags;
var Results: array[0..1] of DWord;
begin
{$IFDEF MPARM_TEST}
  Results[0]:=17;
{$ELSE}
  Results[0]:=0;
{$ENDIF}
  Results[1]:=$600D0099; while true do;
end.
''')
    project = config.write(base/'MparmFlags.mppar', '''[DEVICE]
Name=STM32F401CC
Clock=16000000
[FILES]
File0=MparmFlags.mpas
Count=1
''')
    out, built, _ = run_driver('positional-pld', ['-N', str(project), '-p', 'stm32f401cc', '-FO', '16.0',
                                                 '-SP', str(flags.parent), 'flags.pld', source.name])
    assert built['target'] == 'STM32F401CC' and built['profile'] == 'release'
    assert built['preprocessing']['definesFiles'][0]['path'] == str(flags)
    values, execution = layout.observe(out, 'MparmFlags', 1, config.MARKER, TARGETS['STM32F401CC'])
    assert values == [17]
    return {'binSha256': built['sha256'], 'flagFile': str(flags), 'values': values, 'execution': execution}


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    goz.serial.verify_snapshot(goz.SNAPSHOT)
    units = read_project(MANIFEST)['files']
    legacy = [
        *native.FLAGS, '-N'+str(MANIFEST), '-SP'+str(goz.SNAPSHOT)+'\\',
        *[name+'.emcl' for name in native.LIBRARIES], *units,
    ]
    diagnostics = [
        run_driver('needs-explicit-fpc-settings', legacy, error='require --fpc-settings'),
        run_driver('unsupported-flag', ['-N', str(MANIFEST), '-HEAP2000'], error='Unsupported option -HEAP2000'),
        run_driver('unknown-library', ['-N', str(MANIFEST), 'Custom.emcl'], '--fpc-settings',
                   error='No project migration rule for vendor library'),
        run_driver('wrong-device', ['-N', str(MANIFEST), '-pSTM32F401CC'], error='differs from the project device'),
        run_driver('oscillator-mismatch', ['-N', str(MANIFEST), '-fo16'], error='differs from the project clock'),
        run_driver('unit-order', ['-N', str(MANIFEST), *units[::-1]], error='must match the order'),
        run_driver('nonmanifest-output', ['-NC:\\ignored\\F401.hex'], error='Expected -N with a .mppar'),
        run_driver('full-manifest', legacy, '--fpc-settings', '--fix', 'goz-systick-reload', *LIBRARY_ARGS,
                   error='PE_I2C1_CR1_bit'),
    ]
    previous = json.loads((ROOT/'reports/goz-f401-project-cli.json').read_bytes())['gozStend']['images']
    images = []
    steps = adxl.source_audit()
    for profile in ('debug', 'release'):
        explicit_profile = [] if profile == 'debug' else ['--profile', 'release']
        out, result, log = run_driver(profile, legacy, '--fpc-settings', '--fpu', 'soft', *explicit_profile,
                                      '--exclude-unit', 'uADXL345401.mpas', '--fix', 'goz-systick-reload', *LIBRARY_ARGS)
        previous_image, = [item for item in previous if item['profile'] == profile]
        assert result['status'] == 'passed' and result['profile'] == profile
        assert result['sha256'] == previous_image['binSha256']
        invocation = result['mparmInvocation']
        assert invocation['clockOptionHz'] == 84_000_000 and invocation['positionalSources'] == units
        assert invocation['vendorLibrariesReplaced'] == [name+'.emcl' for name in native.LIBRARIES]
        assert invocation['vendorOptionsReplaced'] == ['-Y', '-DL', '-SSA', '-O11111114']
        assert 'MPARM002: FPC replaces:' in log and 'mparmInvocation' not in log
        image = Path(result['elf']).with_suffix('.bin')
        assert sha(image) == result['sha256']
        symbols = {parts[2]: int(parts[0], 16) for line in image.with_suffix('.symbols.txt').read_text().splitlines()
                   if len(parts := line.split()) == 3}
        replay = adxl.simulate(image.read_bytes(), TARGETS['STM32F401RC'], symbols, steps=steps)
        assert replay == previous_image['adxl']
        images.append({'profile': profile, 'binSha256': result['sha256'], 'image': image.relative_to(ROOT).as_posix(),
                       'buildResult': (out/'build-result.json').relative_to(ROOT).as_posix(),
                       'invocation': invocation, 'adxl': replay})
    goz.serial.verify_snapshot(goz.SNAPSHOT)
    report = {'status': 'passed', 'createdUtc': datetime.now(timezone.utc).isoformat(),
              'scriptSha256': sha(Path(__file__)), 'images': images, 'rejections': diagnostics, 'positionalPld': positional_pld(),
              'sources': {name: sha(ROOT/name) for name in ('apc.py', 'compat/mparm.py', 'compat/project.py')}}
    (ROOT/'reports/goz-f401-mparm-cli.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print('mPARM-shaped CLI: 2 GozStend builds and', len(diagnostics), 'rejections verified')


if __name__ == '__main__':
    main()
