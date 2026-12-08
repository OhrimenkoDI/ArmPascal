"""Check real ARM whole-register loads against an explicit F401 receive model."""
from datetime import datetime, timezone
import json
from unittest.mock import patch

import apc
from compat.frontend import CompatibilityError
from compat.project import read_project
from compat.targets import TARGETS
from emulator_version import engine_info
import run_record_layout as layout
import run_project_scope as scope
from run_systick_legacy import corrected_unit, sha
from compat.corpus import verify_snapshot
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ


ROOT = apc.ROOT
WORK = ROOT/'build/serial-reads'
LIBRARY = 'serial-reads-f401'
SR, DR, NDTR = 0x40011000, 0x40011004, 0x4002648C
MARKER = 0x600D0099
SOURCE = '''program SerialWordProbe;
var LocalTC: sbit at USART1_SR.B6;
    StatusWord, Discarded, DataWord, CountWord: DWord;
    Received: Byte;
    Results: array[0..6] of DWord;
begin
  if LocalTC then Results[0] := 1 else Results[0] := 0;
  StatusWord := USART1_SR;
  if (StatusWord and $10) <> 0 then begin
    Discarded := USART1_DR;
    Received := 128 - DMA2_S5NDTR;
  end else Received := 255;
  Results[1] := StatusWord;
  Results[2] := Received;
  Discarded := USART1_SR;
  Discarded := USART1_DR;
  Discarded := DMA2_S5NDTR;
  DataWord := USART1_DR;
  CountWord := DMA2_S5NDTR;
  StatusWord := USART1_SR;
  Results[3] := DataWord;
  Results[4] := CountWord;
  Results[5] := StatusWord;
  Results[6] := $600D0099;
  while true do;
end.
'''


def write(path, source):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(source.replace('\n', '\r\n').encode('ascii'))
    return path


def expected(status, data, count):
    cleared = status & ~0x3F  # Model the checked SR/DR flag clear sequence.
    wanted = [(SR, status), (SR, status)]
    if status & 0x10:
        wanted.extend([(DR, data), (NDTR, count)])
    wanted.extend([(SR, cleared if status & 0x10 else status), (DR, data), (NDTR, count),
                   (DR, data), (NDTR, count), (SR, cleared)])
    results = [int(bool(status & 0x40)), status, 128-count if status & 0x10 else 255, data, count, cleared]
    return results, [['read', address, 4, value] for address, value in wanted]


def observe(out, target, status, data, count, expected_trace):
    original = layout.Uc
    trace = []
    pending_sr = False

    def factory(*args):
        cpu = original(*args)

        def peripheral(uc, access, address, width, value, user):
            nonlocal status, pending_sr
            assert access == UC_MEM_READ and width == 4, (access, address, width)
            if address == SR:
                value = status
                pending_sr = True
            elif address == DR:
                value = data
                status &= ~0x20
                if pending_sr:
                    status &= ~0x1F
                pending_sr = False
            else:
                assert address == NDTR, hex(address)
                value = count
            uc.mem_write(address, value.to_bytes(4, 'little'))
            trace.append(['read', address, width, value])

        # Install the hook after the runner selects the Cortex model.
        emu_start = cpu.emu_start

        def start(*args, **kwargs):
            cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, peripheral, begin=0x40000000, end=0x5FFFFFFF)
            return emu_start(*args, **kwargs)

        cpu.emu_start = start
        return cpu

    with patch.object(layout, 'Uc', factory):
        values, stats = layout.observe(out, 'SerialWordProbe', 6, MARKER, target)
    assert trace == expected_trace, (trace, expected_trace)
    return values, stats, trace


def positive(report):
    source = write(WORK/'inputs/SerialWordProbe.mpas', SOURCE)
    report['inputHashes'][source.relative_to(ROOT).as_posix()] = sha(source)
    cases = [(0xF9, 0x131, 0), (0xB0, 0xFF, 1), (0x90, 0x00, 128), (0xEB, 0xA5, 65535), (0x80, 0x0F, 127)]
    for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
        target = TARGETS[name]
        for profile in ('debug', 'release'):
            out = WORK/name/profile
            build = apc.build(source, [], out, profile, target=name, libraries=[LIBRARY])
            assert sha(out/'SerialWordProbe.bin') == build['sha256']
            image = {'target': name, 'profile': profile, 'imageSha256': build['sha256'],
                     'flashBytes': build['flashBytes'], 'staticRamBytes': build['staticRamBytes'], 'scenarios': []}
            for status, data, count in cases:
                wanted, wanted_trace = expected(status, data, count)
                actual, stats, trace = observe(out, target, status, data, count, wanted_trace)
                assert actual == wanted, (actual, wanted)
                image['scenarios'].append({'inputs': [status, data, count], 'values': actual, 'trace': trace, 'execution': stats})
            report['images'].append(image)
            print(name, profile, len(cases), 'MMIO scenarios passed', flush=True)


def negative(report):
    for name, declaration, statement, target, diagnostic in (
            ('write', '', 'USART1_SR := 0;', 'STM32F401CC', 'MP029: Whole serial register writes'),
            ('count-write', '', 'DMA2_S5NDTR := 12;', 'STM32F401CC', 'MP029: Whole serial register writes'),
            ('address', '', 'X := DWord(@USART1_DR);', 'STM32F401CC', 'MP029: Serial register address binding'),
            ('compound', '', 'X := USART1_SR + USART1_DR;', 'STM32F401CC', 'MP029: Expected a direct'),
            ('field', '', 'X := USART1_DR.FieldName;', 'STM32F401CC', 'MP029: Expected a direct'),
            ('bit-field', '', 'X := USART1_DR.B3;', 'STM32F401CC', 'MP022:'),
            ('shadow', 'USART1_SR: DWord;', 'X := USART1_SR;', 'STM32F401CC', 'MP023: Declaration shadows'),
            ('foreign-cpu', '', 'X := USART1_SR;', 'STM32G030F6', 'LIB001:'),
    ):
        source = write(WORK/'inputs'/f'{name}.mpas', f'program Negative; var X: DWord; {declaration}\nbegin {statement} end.\n')
        out = WORK/'negative'/name
        try:
            apc.build(source, [], out, 'debug', target=target, libraries=[LIBRARY])
        except (CompatibilityError, ValueError) as exc:
            assert diagnostic in str(exc), (name, str(exc))
            assert not (out/'build-result.json').exists()
            report['negative'].append({'case': name, 'diagnostic': str(exc)})
        else:
            raise AssertionError(name)


def project_attempt(report, extra_libraries=(), *, expected=('MP029', 217, 'address binding')):
    snapshot = ROOT/'legacy-snapshots/autonomy-20261206/GozStend'
    verify_snapshot(snapshot)
    project = snapshot/'F401.mppar'
    cfg = read_project(project)
    original, derived, correction = corrected_unit()
    listed = [snapshot/p.replace('\\', '/') for p in cfg['files'] if p.lower().endswith('.mpas')]
    assert listed.count(original) == 1 and all(p.resolve().is_relative_to(snapshot) for p in listed)
    files = [derived if p == original else p for p in listed]
    defines = [snapshot/p.replace('\\', '/') for p in cfg['definesFiles']]
    dependencies = json.loads((ROOT/'reports/include-dependencies.json').read_bytes())['bindings']
    includes = [ROOT/p for p in dependencies.get('GozStend/F401.mppar', [])]
    for directory in includes:
        assert directory.resolve().is_relative_to(ROOT/'legacy-snapshots/include-dependencies')
        verify_snapshot(directory)
    report['inputHashes'].update({p.relative_to(ROOT).as_posix(): sha(p) for p in [project, *files, *defines]})
    out = WORK/'GozStend'
    libraries = ['gpio-f401', 'nvic-f401', 'systick-f401', LIBRARY, *extra_libraries]
    try:
        apc.build(files[0], files[1:], out, 'release', target=cfg['target'], legacy_cli_scope=True,
                  libraries=libraries, defines_files=defines, include_dirs=includes)
    except (CompatibilityError, RuntimeError) as exc:
        code, line, message = expected
        if code is None:
            assert isinstance(exc, RuntimeError) and f'({line},' in str(exc) and message in str(exc), str(exc)
        else:
            assert isinstance(exc, CompatibilityError) and exc.code == code and exc.line == line and message in exc.message, str(exc)
        assert not (out/'build-result.json').exists()
        report['projectAttempt'] = {'status': 'rejected', 'target': cfg['target'], 'libraries': libraries, 'reloadCorrection': correction,
                                    'diagnostic': str(exc), 'snapshotManifestSha256': sha(snapshot/'corpus-manifest.json')}
    else:
        raise AssertionError('Expected outstanding GozStend DMA dependencies')
    finally:
        verify_snapshot(snapshot)


def scope_regression(report):
    saved = ROOT/'reports/project-scope-validation.json'
    old = json.loads(saved.read_bytes())
    new = {'nativeComparisons': [], 'additional': [], 'inputHashes': {}}
    with patch.object(scope, 'WORK', WORK/'scope-regression'):
        scope.native_matrix(new)
        scope.additional_probes(new)
    for subset in ('nativeComparisons', 'additional'):
        for before, after in zip(old[subset], new[subset], strict=True):
            assert before.get('values') == after.get('values')
            assert before.get('imageSha256') == after.get('imageSha256')
    report['scopeRegression'] = {'baselineReportSha256': sha(saved), 'imagesUnchanged': old['summary']['armImages'],
                                 'rejectionsRepeated': old['summary']['rejections']}


def main():
    tracked = [ROOT/'tests'/p for p in ('run_serial_reads.py', 'run_record_layout.py', 'run_project_scope.py',
                                      'run_systick_legacy.py', 'emulator_version.py')]
    tracked += [ROOT/'apc.py', ROOT/'libraries/stm32/MikroSerialReadsF401.pas',
                ROOT/'libraries/stm32/ArmSerialBitsF401.pas', *(ROOT/'compat').glob('*.py')]
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(), 'hardwareAccessed': False,
              'compilerSha256': sha(scope.COMPILER), 'emulator': engine_info(), 'inputHashes': {},
              'sourceHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in tracked}, 'images': [], 'negative': []}
    try:
        positive(report)
        negative(report)
        project_attempt(report)
        scope_regression(report)
        assert all(sha(ROOT/p) == h for p, h in report['inputHashes'].items())
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', failure=str(exc))
        raise
    finally:
        (ROOT/'reports/serial-reads-validation.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
