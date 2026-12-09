"""Compare the compiled main-cycle conversions with archived Aero15t Thumb code."""

import itertools
import json

from unicorn.arm_const import UC_ARM_REG_FPSCR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1

import apc
from audit_aero15t_dtcm_startup import LISTING, LISTING_SHA
from compat import armbuild
from compat.aero15t_real_to_int import REAL_UNIT, main_graph_speed, main_offset, status_mask
from compat.rtl import ensure_compact_rtl
from compat.targets import get_target
from run_f767_aero15t_real_to_int import BASES, DELTAS, SETTINGS, prepared, run
from run_f767_goz_uart import EXIT, load, read_symbols, store
from run_f767_goz_window_legacy_math import write
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/f767-aero15t-main-values'
NAME = 'Aero15tMainValues'
SEGMENTS = {
    'mask': (0x0800CE66, 0x0800CE82, (0x0800D140, 0x0800D13C)),
    't': (0x0800D5AA, 0x0800D5CA, (0x0800D77C, 0x0800D780, 0x0800D778)),
    'p': (0x0800D662, 0x0800D682, (0x0800D7A0, 0x0800D7A4, 0x0800D778)),
    'graph': (0x0800D35C, 0x0800D37A, (0x0800D4AC, 0x0800D4B0)),
}
MASKS = (0, 1, 0xFFFF, 0x10000, 0x80000000, 0x80000001, 0xFFFF0000, 0xFFFFFFFF)


def reference():
    cpu = prepared(native(SEGMENTS, listing=LISTING, checksum=LISTING_SHA))
    results = {}
    start, stop, (src, dst) = SEGMENTS['mask']
    addresses = (start, stop, load(cpu, src), load(cpu, dst))
    for value in MASKS:
        expected = 0xFFFFFFFF if value & 0xFFFF == 0 else 0
        actual = run(cpu, addresses, UC_ARM_REG_R0, value, 0, 0)
        assert actual == (expected, 0), (value, actual)
        results['mask', value, 0] = actual
    for axis, constant in (('t', 0x45823555), ('p', 0x457D5556)):
        start, stop, (src, literal, dst) = SEGMENTS[axis]
        assert load(cpu, literal) == constant
        addresses = (start, stop, load(cpu, src), load(cpu, dst))
        for value, settings in itertools.product(BASES, SETTINGS):
            results[axis, value, settings] = run(cpu, addresses, UC_ARM_REG_R0, value, 0, settings)
    start, stop, (src, scale) = SEGMENTS['graph']
    address = load(cpu, src)
    assert load(cpu, scale) == 0x461C4000
    for value, settings in itertools.product(DELTAS, SETTINGS):
        store(cpu, address, value)
        cpu.reg_write(UC_ARM_REG_FPSCR, settings)
        cpu.emu_start(start | 1, stop, count=200)
        assert cpu.reg_read(UC_ARM_REG_PC) == stop
        results['graph', value, settings] = cpu.reg_read(UC_ARM_REG_R1), cpu.reg_read(UC_ARM_REG_FPSCR)
    return results


def main():
    source = write(WORK / (NAME + '.pp'), f'''program {NAME};
{{$mode objfpc}}{{$H-}}
uses {REAL_UNIT};
var Converted: DWord;
procedure ProbeMask(Value: DWord);
begin Converted := {status_mask('Value')}; end;
procedure ProbeT(Value: LongInt);
begin Converted := DWord({main_offset('Value', 't')}); end;
procedure ProbeP(Value: LongInt);
begin Converted := DWord({main_offset('Value', 'p')}); end;
procedure ProbeGraph(Value: Single);
begin Converted := DWord(LongInt({main_graph_speed('Value')})); end;
begin
  ProbeMask(0); ProbeT(0); ProbeP(0); ProbeGraph(0.0);
  while true do;
end.
''')
    archived = reference()
    target = get_target('STM32F767ZI')
    backend = apc.backend()
    fpu = target.hardware_fpu
    rtl = ensure_compact_rtl(backend, target.arch, fpu)
    report = {}
    for profile in ('debug', 'release'):
        out = WORK / profile
        cfg = {'root': apc.ROOT, 'name': NAME, 'source': source, 'output': out,
               'compiler': apc.ROOT / 'fpc-arm/source/compiler/ppcrossarm.exe', 'rtl': rtl,
               'board': apc.ROOT / 'fpc-arm/board', 'unitPaths': [apc.ROOT / 'compat/runtime'],
               'target': target.name, 'fpu': fpu}
        result = armbuild.build(cfg, profile, backend)
        symbols = read_symbols(out / (NAME + '.symbols.txt'))
        cpu = prepared((out / (NAME + '.bin')).read_bytes(), symbols)
        dest, = (value for name, value in symbols.items() if name.endswith('_$$_CONVERTED'))
        forms = {'mask': 'LONGWORD', 't': 'LONGINT', 'p': 'LONGINT', 'graph': 'SINGLE'}
        entries = {kind: next(value for name, value in symbols.items()
                              if name.endswith(f'_$$_PROBE{kind.upper()}${param}'))
                   for kind, param in forms.items()}
        for (kind, value, settings), expected in archived.items():
            actual = run(cpu, (entries[kind], EXIT, dest, dest), UC_ARM_REG_R0, 0, value & 0xFFFFFFFF, settings)
            assert actual == expected, (profile, kind, value, settings, actual, expected)
        report[profile] = {'observations': len(archived), 'sha256': result['sha256']}
        print(profile, len(archived), 'Aero15t status masks, offsets and graph conversions match', flush=True)
    (WORK / 'machine.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
