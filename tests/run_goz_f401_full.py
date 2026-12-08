"""Reproduce the full GozStend build and execute its ADXL paths on modeled F401."""

from datetime import datetime, timezone
import json
from pathlib import Path

import apc
from compat.fixes import GOZ_ADXL_SHA256, prepare_fixed_sources
from compat.targets import TARGETS
import run_dma_config as config
import run_goz_f401_adxl_init as adxl
import run_goz_f401_clock_startup as clock
import run_goz_f401_project_cli as cli
import run_goz_f401_soft_i2c as goz
import run_i2c1_f401 as i2c
import run_i2c1_f401_write as transfer
from run_systick_legacy import sha


ROOT = apc.ROOT
WORK = ROOT/'build/goz-full'
TARGET = TARGETS['STM32F401RC']
LIBRARIES = [*goz.LIBRARIES, 'i2c1-f401', 'clock-hse25-f401']
FIXES = ['goz-systick-reload', 'goz-adxl-hardware-i2c']
HARDWARE_UNIT = goz.SNAPSHOT/'uADXL345401.mpas'


def build_options():
    return [arg for option, values in (('--library', LIBRARIES), ('--fix', FIXES))
            for value in values for arg in (option, value)]


def verify_fix():
    source = HARDWARE_UNIT.read_bytes().decode('cp1251')
    transformed, edits, _ = prepare_fixed_sources([HARDWARE_UNIT], [source], FIXES[1:])
    assert not edits
    assert sha(HARDWARE_UNIT) == GOZ_ADXL_SHA256
    assert list(map(len, source.splitlines(keepends=True))) == list(map(len, transformed[0].splitlines(keepends=True)))
    changed = config.write(WORK/'changed'/HARDWARE_UNIT.name, source.encode('ascii', errors='replace').decode('ascii'))
    try:
        prepare_fixed_sources([changed], [changed.read_bytes().decode('cp1251')], FIXES[1:])
    except ValueError as exc:
        assert 'FIX001:' in str(exc) and GOZ_ADXL_SHA256 in str(exc)
    else:
        raise AssertionError('The hardware fix accepted different source bytes')


def hardware_model(profile):
    name = 'GozADXLHardwareProbe'
    source = config.write(WORK/'probe'/f'{name}.mpas', f'''program {name};
uses uADXL345;
var Results: array[0..1] of DWord;
begin
  ADXL345Init();
  Results[0]:=42;
  Results[1]:=$600D0099; while true do;
end.
''')
    out = WORK/'probe'/profile
    result = apc.build(source, [HARDWARE_UNIT], out, profile, target=TARGET.name,
                       libraries=['i2c1-f401'], fixes=FIXES[1:])
    startup = [*i2c.clock_reads(0), *i2c.init_writes(16, 80, 17)]
    scenarios = {case: events for case, events, _ in transfer.cases()}
    results = []
    for case in ('seven-bytes', 'address-nack'):
        halt = case == 'address-nack'
        events = [*startup, *scenarios[case]]
        execution = config.observe(out, TARGET, events, halt=halt, image_name=name)
        if halt:
            assert execution is None
        else:
            assert execution[0] == [42]
        results.append({'case': case, 'expectedHalt': halt, 'mmio': events, 'execution': execution})
    return {'binSha256': result['sha256'], 'disasmSha256': sha(out/f'{name}.disasm.txt'), 'checks': results}


def symbols_at(path):
    return {parts[2]: int(parts[0], 16) for line in path.read_text().splitlines()
            if len(parts := line.split()) == 3}


def full_application(profile):
    out = WORK/profile
    result = cli.build_cli(goz.SNAPSHOT/'F401.mppar', out, '--profile', profile, *build_options())
    project = result['legacyProject']
    assert result['target'] == TARGET.name and project['clockHz'] == 84000000
    assert len(project['sources']) == 10 and project['excludedUnits'] == []
    assert [row['id'] for row in result['sourceFixes']] == FIXES
    assert (out/'uADXL345.ppu').is_file()
    image = Path(result['elf']).with_suffix('.bin')
    assert sha(image) == result['sha256']
    data = image.read_bytes()
    symbols = symbols_at(image.with_suffix('.symbols.txt'))
    replay = adxl.simulate(data, TARGET, symbols, steps=adxl.source_audit())
    reference = json.loads((ROOT/'reports/goz-f401-adxl-init.json').read_bytes())['images']
    expected, = [item for item in reference if item['profile'] == profile]
    assert replay == expected['emulatorStartup']
    return {'profile': profile, 'image': image.relative_to(ROOT).as_posix(), 'binSha256': result['sha256'],
            'disasmSha256': sha(image.with_suffix('.disasm.txt')), 'flashBytes': result['flashBytes'],
            'staticRamBytes': result['staticRamBytes'], 'project': project, 'sourceFixes': result['sourceFixes'],
            'clockStartup': clock.startup_checks(data, TARGET, symbols), 'adxl': replay,
            'hardwareModuleModel': hardware_model(profile)}


def main():
    goz.serial.verify_snapshot(goz.SNAPSHOT)
    verify_fix()
    images = [full_application(profile) for profile in ('debug', 'release')]
    goz.serial.verify_snapshot(goz.SNAPSHOT)
    report = {'status': 'passed', 'createdUtc': datetime.now(timezone.utc).isoformat(),
              'hardwareAccessed': False,
              'sourceHashes': {path.relative_to(ROOT).as_posix(): sha(path)
                               for path in (Path(__file__), ROOT/'compat/fixes.py', HARDWARE_UNIT)},
              'images': images}
    (ROOT/'reports/goz-f401-full-build.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print('GozStend full 10-source Debug/Release builds and ADXL models passed')


if __name__ == '__main__':
    main()
