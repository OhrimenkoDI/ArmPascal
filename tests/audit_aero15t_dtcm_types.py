"""Compile only the Aero15t record declarations and exercise their DTCM views."""

import argparse
import json
from pathlib import Path
from unittest.mock import patch

import apc
from arm_emulator import execute_target
import compare_targets as native
from compat.callback_project import Module
from compat.corpus import sha, verify_snapshot
from compat.device_flags import KNOWN_PREDEFINED, predefined_flags
from compat.frontend import tokenize
from compat.includes import IncludeResolver
from compat.preprocessor import flags_from_pld, preprocess
from compat.project import build_inputs, read_source
from compat.aero15t_dtcm import type_graph
from compat.targets import get_target
from run_record_strings import native_values


ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / 'legacy-snapshots/autonomy-20261206/Aero15t'
INCLUDES = ROOT / 'legacy-snapshots/include-dependencies/3ce0184da6850537'
WORK = ROOT / 'build/aero15t-dtcm-types'
TARGET = get_target('STM32F767ZI')
DECLARATION_INPUTS = ('VarConst/uMainVar.mpas', 'VarConst/uMainType.mpas',
                      'Model/uModelData.mpas', 'Driver/uDriveDCPC.mpas')
MARKER = 0x600D00A2
EXPECTED = [1288, 564, 232, 536, 768, 0x44, 0x11223344, 0xAA55CCDD, 0x7B, 0x5E, 0xC2]
DTCM_WRITES = [(0x2000EFFB, 1, 0x5E), (0x2000F5D8, 1, 0xC2),
               (0x2000EFFC, 4, 0xAA55CCDD), (0x2000F300, 4, 0x11223344),
               (0x2000F5D7, 1, 0x7B)]


def project_modules():
    listed, flags_files, includes, _ = build_inputs(PROJECT / 'Aero15t.mppar', (), (INCLUDES,))
    paths = [*listed, PROJECT / 'Model/uModelData.mpas', PROJECT / 'Libs/uGeometry.mpas']
    loader = IncludeResolver({path.parent for path in paths}, includes)
    flags = predefined_flags(TARGET.name)
    for path in flags_files:
        flags.update(flags_from_pld(read_source(path)[0], str(path)))
    modules = {}
    for name in DECLARATION_INPUTS:
        path = PROJECT / name
        source, _ = preprocess(read_source(path)[0], str(path), flags, include_loader=loader,
                               known_flags=KNOWN_PREDEFINED)
        module = Module([t for t in tokenize(source, str(path)) if t.kind not in ('comment', 'space')], str(path))
        modules[module.name] = module
    return modules




def fixture(declarations):
    text = f'''program AeroTypeProbe;
type
{declarations}
  RawPointer = ^Byte;
  WordPointer = ^DWord;
  RecordPointer = ^Probe_tmainvar;
var Layout: Probe_tmainvar;
    Overlay: RecordPointer;
    Raw: RawPointer;
    Words: WordPointer;
    Results: array[0..{len(EXPECTED)}] of DWord;
begin
  Results[0] := SizeOf(Layout);
  Results[1] := SizeOf(Layout.SRL4Pack);
  Results[2] := DWord(@Layout.SRL4Pack) - DWord(@Layout);
  Results[3] := DWord(@Layout.SRL4Pack.SafStatus1) - DWord(@Layout.SRL4Pack);
  Results[4] := DWord(@Layout.SRL4Pack.SafStatus1) - DWord(@Layout);
  Raw := RawPointer($2000EFFB);
  Raw^ := $5E;
  Raw := RawPointer($2000F5D8);
  Raw^ := $C2;
  Words := WordPointer($2000EFFC);
  Words^ := $AA55CCDD;
  Overlay := RecordPointer($2000F000);
  Overlay^.SRL4Pack.SafStatus1 := $11223344;
  Raw := RawPointer($2000F300);
  Results[5] := Raw^;
  Words := WordPointer($2000F300);
  Results[6] := Words^;
  Words := WordPointer($2000EFFC);
  Results[7] := Words^;
  Raw := RawPointer($2000F5D7);
  Raw^ := $7B;
  Results[8] := Raw^;
  Raw := RawPointer($2000EFFB);
  Results[9] := Raw^;
  Raw := RawPointer($2000F5D8);
  Results[10] := Raw^;
  Results[{len(EXPECTED)}] := ${MARKER:08X};
  while true do;
end.
'''
    folder = WORK / 'inputs'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / 'AeroTypeProbe.mpas'
    data = text.replace('\n', '\r\n').encode('ascii')
    if path.exists():
        assert path.read_bytes() == data, path
    else:
        path.write_bytes(data)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-only', action='store_true')
    args = parser.parse_args()
    requested = (PROJECT, INCLUDES)
    before = [verify_snapshot(path) for path in requested]
    declarations, names = type_graph(project_modules())
    source = fixture(declarations)
    with patch.object(native, 'WORK', WORK / 'native'):
        compiler = native.prepare_native(TARGET)
        out, built = native.build_native(compiler, TARGET, source, [])
        values = native_values(out, built, TARGET, compiler, source.stem, len(EXPECTED), MARKER)
    assert values == EXPECTED, values
    report = {'declarations': names, 'sourceSha256': sha(source), 'mPARM': {'values': values,
              'binSha256': built['sha256']}, 'profiles': {}, 'hardwareTested': False}
    if not args.native_only:
        for profile in ('debug', 'release'):
            out = WORK / profile
            built = apc.build(source, [], out, profile, target=TARGET.name)
            # Set the emulator's watched range for this fixture after building.
            with patch('compat.absolute_ram.WINDOW_START', 0x2000EFFC), patch('compat.absolute_ram.WINDOW_END', 0x2000F5D8):
                values, trace = execute_target(out, source.stem, len(EXPECTED), MARKER, TARGET, inspect_dtcm=True)
            assert values == EXPECTED, (profile, values)
            assert trace['dtcmWrites'] == DTCM_WRITES, (profile, trace['dtcmWrites'])
            report['profiles'][profile] = {'values': values, 'dtcmWrites': trace['dtcmWrites'], 'binSha256': built['sha256']}
    assert [verify_snapshot(path) for path in requested] == before
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
