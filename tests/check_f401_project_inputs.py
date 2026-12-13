"""Recheck F401 project file selection on local snapshots. Never execute these images."""
from pathlib import Path
import hashlib
import json
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests'), str(ROOT/'tmp/testdeps')]
import apc
import build_servo_f401_usb as servo
import run_goz_f401_soft_i2c as stand
from compat.corpus import verify_snapshot
from compat.project import build_inputs, read_project, resolved_exclusions
from compat.targets import get_target

WORK = ROOT/'build/ordinary-units-1052/projects'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def probe(project, libraries, fix, omitted, additional, cpu):
    base = project.parent
    verify_snapshot(base)
    cfg = read_project(project)
    assert cfg['target'] == cpu
    target = get_target(cpu)
    paths = [(base/entry).resolve() for entry in cfg['paths']+cfg['files']]
    assert all(p.is_relative_to(ROOT) for p in paths)
    assert all(p.is_relative_to(base) for p in paths if p.is_file())
    assert all(p.resolve().is_relative_to(ROOT) for p in additional)
    listed, flags, search, meta = build_inputs(project, [omitted])
    assert not flags and not search
    assert resolved_exclusions(meta) == [(omitted, base/omitted)]
    assert not any((base/omitted).samefile(p) for p in listed+additional)
    report = dict(target=cpu, projectSha256=digest(project), excluded=omitted,
                  excludedSha256=digest(base/omitted), listedCount=len(cfg['files']),
                  retained=len(listed), fix=fix, libraries=libraries, images={},
                  inputs={p.relative_to(ROOT).as_posix():digest(p) for p in listed+additional})
    for full in (True, False):
        for profile in ('debug', 'release'):
            mode = ('listed-' if full else 'adapted-')+profile
            folder = WORK/cpu/mode
            try:
                result = apc.build(project, [] if full else additional, folder, profile,
                                   libraries=libraries, fixes=[fix],
                                   exclude_units=[] if full else [omitted])
            except (ValueError, RuntimeError) as err:
                assert not (folder/'build-result.json').exists()
                report['images'][mode] = dict(error=str(err).splitlines()[0].replace(str(ROOT),'<root>'))
                print(cpu, mode, report['images'][mode], flush=True)
                continue
            legacy = result['legacyProject']
            assert legacy['excludedUnits'] == ([] if full else [omitted])
            assert legacy['additionalSources'] == ([] if full else list(map(str, additional)))
            assert result['target'] == cpu and result['profile'] == profile
            binary = folder/(project.stem+'.bin')
            if not binary.is_file():
                binary, = folder.glob('*.bin')
            disasm = binary.with_suffix('.disasm.txt')
            initial, reset = struct.unpack_from('<II', binary.read_bytes())
            assert initial == target.stack_top and reset & 1
            assert target.flash_base <= reset-1 < target.flash_base+binary.stat().st_size
            assert digest(binary) == result['sha256']
            assert 'bl' in disasm.read_text('ascii')
            report['images'][mode] = dict(sha256=digest(binary), disasm=digest(disasm),
                                          flash=result['flashBytes'], ram=result['staticRamBytes'],
                                          compiler=result['compilerSha256'], reset=hex(reset))
            print(cpu, mode, report['images'][mode], flush=True)
    verify_snapshot(base)
    assert all(digest(ROOT/name) == h for name, h in report['inputs'].items())
    return report


def verified_stand():
    """Never repair a legacy snapshot in place. Accept only the archived manifest bytes."""
    source = stand.SNAPSHOT
    manifest = source/'corpus-manifest.json'
    assert digest(manifest) == 'e46482f7bbc5394521fcb5d3cf82c42f49076326dc47794291ba2965086af99e'
    dest = WORK/'private/GozStend'
    assert dest.resolve() == dest
    archive = ROOT/'build/goz-f401-native-debug/20261208T093733Z/inputs/F401.mpas'
    origins = {}
    for entry in json.loads(manifest.read_bytes())['files']:
        name = entry['path']
        src = source/name
        expected = entry['sha256']
        assert src.resolve().is_relative_to(source)
        if name == 'F401.mpas' and (not src.exists() or digest(src) != expected):
            src = archive
        assert src.resolve().is_relative_to(ROOT) and digest(src) == expected, src
        dst = dest/name
        assert dst.resolve().is_relative_to(dest)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists():
            with dst.open('xb') as f:
                f.write(src.read_bytes())
        assert digest(dst) == expected
        origins[name] = dict(source=src.relative_to(ROOT).as_posix(), sha256=expected)
    target = dest/manifest.name
    if not target.exists():
        with target.open('xb') as f:
            f.write(manifest.read_bytes())
    assert digest(target) == digest(manifest)
    verify_snapshot(dest)
    return dest, origins


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    private, origins = verified_stand()
    rows = [probe(servo.SERVO/'ServoEEPROM.mppar', servo.LIBRARIES, 'servo-flash-addresses',
                  'uUSBOTGCDC401.mpas', [servo.SERVO/'uMCUConfig.mpas',
                  *(ROOT/'libraries/usb'/(name+'.mpas') for name in servo.USB_UNITS)], 'STM32F401CC'),
            probe(private/'F401.mppar', stand.LIBRARIES, 'goz-systick-reload',
                  'uADXL345401.mpas', [], 'STM32F401RC')]
    result = dict(executed=False, hardwareTested=False, projects=rows, standInputs=origins)
    (WORK/'observed.json').write_bytes((json.dumps(result, indent=2)+'\n').encode())
    assert all('sha256' in row['images']['adapted-'+p] for row in rows for p in ('debug', 'release'))


if __name__ == '__main__':
    main()
