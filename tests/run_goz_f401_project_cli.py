"""Verify .mppar ingestion through the normal ARM Pascal command line."""

from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys

from compat.targets import TARGETS
import run_dma_config as config
import run_goz_f401_adxl_init as adxl
import run_goz_f401_soft_i2c as goz
import run_record_layout as layout
from run_systick_legacy import sha


ROOT = goz.ROOT
WORK = ROOT/'build/goz-f401-project-cli'
LIBRARY_ARGS = [arg for library in goz.LIBRARIES for arg in ('--library', library)]


def build_cli(source, out, *options, error=None):
    args = [sys.executable, str(ROOT/'apc.py'), 'build', str(source), '--output', str(out), *options]
    run = subprocess.run(args, cwd=ROOT, capture_output=True, timeout=90)
    log = (run.stdout + run.stderr).decode('utf-8', errors='replace')
    (out.parent/f'{out.name}.log').write_text(log, encoding='utf-8')
    marker = out/'build-result.json'
    if error is not None:
        assert run.returncode == 1 and error in log and not marker.exists(), (error, log[-3000:])
        return {'command': args[2:], 'diagnostic': next(line for line in log.splitlines() if error in line)}
    assert run.returncode == 0, log[-3500:]
    result = json.loads(marker.read_bytes())
    assert result['status'] == 'passed'
    return result


def miniature_project():
    base = WORK/'manifest-example'
    manifest = config.write(base/'Project.probe.mppar', '''[DEVICE]
Name=STM32F401CC
Clock=16000000
[FILES]
File1=SharedCalculation.mpas
File0=ProjectCliProbe.mpas
Count=2
[PLDS]
File0=project.pld
Count=1
[SEARCH_PATH]
Path0=lib
Path1=missing
Count=2
''')
    main = config.write(base/'ProjectCliProbe.mpas', '''program ProjectCliProbe;
var Results: array[0..1] of DWord;
begin
  Results[0]:=SharedResult();
  Results[1]:=$600D0099; while true do;
end.
''')
    unit = config.write(base/'lib/SharedCalculation.mpas', '''unit SharedCalculation;
function SharedResult(): DWord;
implementation
{$I Limits.inc}
function SharedResult(): DWord;
begin
  SharedResult:=SharedLimit;
end;
end.
''')
    include_file = config.write(base/'lib/Limits.inc', '''{$IFDEF PROJECT_CLI_PROBE}
const SharedLimit=423;
{$ELSE}
const SharedLimit=0;
{$ENDIF}
''')
    pld = config.write(base/'project.pld', 'PROJECT_CLI_PROBE\n')
    before = {path: sha(path) for path in (manifest, main, unit, include_file, pld)}
    out = WORK/'example-release'
    result = build_cli(manifest, out, '--profile', 'release')
    assert result['target'] == 'STM32F401CC' and result['legacyProject']['clockHz'] == 16000000
    assert result['legacyProject']['sources'] == [str(main), str(unit)]
    assert result['legacyProject']['searchPaths'] == [str(base/'lib')]
    assert result['legacyProject']['missingSearchPaths'] == [str(base/'missing')]
    assert result['preprocessing']['definesFiles'][0]['path'] == str(pld)
    values, execution = layout.observe(out, 'ProjectCliProbe', 1, config.MARKER, TARGETS['STM32F401CC'])
    assert values == [423]
    bad_exclude = build_cli(manifest, out, '--exclude-unit', main.name,
                            error='PROJ001: '+str(manifest)+': --exclude-unit must match a listed unit')
    parse_error = config.write(base/'malformed.mppar', 'no section\n')
    malformed = build_cli(parse_error, out, error='PROJ001')
    assert all(sha(path) == digest for path, digest in before.items())
    return {'binSha256': result['sha256'], 'values': values, 'execution': execution,
            'project': result['legacyProject'], 'badExclude': bad_exclude, 'malformedManifest': malformed}


def full_application():
    manifest = goz.SNAPSHOT/'F401.mppar'
    timing = goz.SNAPSHOT/'uTiming.mpas'
    goz.serial.verify_snapshot(goz.SNAPSHOT)
    reference = json.loads((ROOT/'reports/goz-f401-adxl-init.json').read_bytes())['images']
    exclusion = ['--exclude-unit', 'uADXL345401.mpas']
    fix = ['--fix', 'goz-systick-reload']
    checks = [
        build_cli(manifest, WORK/'no-fix', *LIBRARY_ARGS, *exclusion, error='SysTick value sets reserved bits'),
        build_cli(manifest, WORK/'all-project-units', *LIBRARY_ARGS, *fix, error='PE_I2C1_CR1_bit'),
    ]
    images = []
    for profile in ('debug', 'release'):
        out = WORK/profile
        result = build_cli(manifest, out, '--profile', profile, '--fpu', 'soft', *LIBRARY_ARGS, *exclusion, *fix)
        expected, = [item for item in reference if item['profile'] == profile]
        assert result['sha256'] == expected['files']['bin']['sha256']
        assert result['target'] == 'STM32F401RC' and result['legacyProject']['clockHz'] == 84000000
        assert result['legacyProject']['excludedUnits'] == ['uADXL345401.mpas']
        assert len(result['legacyProject']['sources']) == 9
        assert result['sourceFixes'][0]['sha256'] == sha(timing)
        assert 'STK_LOAD:=0xFFFFFFFF;' in timing.read_text(encoding='cp1251')
        image = Path(result['elf']).with_suffix('.bin')
        assert sha(image) == result['sha256']
        symbols = {parts[2]: int(parts[0], 16) for line in image.with_suffix('.symbols.txt').read_text().splitlines()
                   if len(parts := line.split()) == 3}
        replay = adxl.simulate(image.read_bytes(), TARGETS['STM32F401RC'], symbols, steps=adxl.source_audit())
        assert replay == expected['emulatorStartup']
        images.append({'profile': profile, 'binSha256': result['sha256'], 'image': image.relative_to(ROOT).as_posix(),
                       'buildResult': (out/'build-result.json').relative_to(ROOT).as_posix(),
                       'project': result['legacyProject'], 'sourceFix': result['sourceFixes'][0], 'adxl': replay})
    goz.serial.verify_snapshot(goz.SNAPSHOT)
    return {'images': images, 'rejections': checks}


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    report = {'status': 'passed', 'createdUtc': datetime.now(timezone.utc).isoformat(),
              'sources': {name: sha(ROOT/name) for name in ('apc.py', 'compat/project.py', 'compat/fixes.py')},
              'scriptSha256': sha(Path(__file__)), 'example': miniature_project(), 'gozStend': full_application()}
    (ROOT/'reports/goz-f401-project-cli.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print('Manifest CLI: target, PLD, includes, error handling and GozStend Debug/Release passed')


if __name__ == '__main__':
    main()
