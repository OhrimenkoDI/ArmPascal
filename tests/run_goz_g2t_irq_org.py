"""Check F767 ISR ORG placement, legacy TIM1 trace and GOZ-G2T frontend cutoff."""

import argparse
import hashlib
import itertools
import json
import re
import struct
from unittest.mock import patch

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R4, UC_ARM_REG_SP)

import apc
from compat.corpus import verify_snapshot
from compat.frontend import CompatibilityError
from compat.targets import get_target
from run_dma_config import write
from run_goz_f401_adxl_init import prepare_image
from run_f767_goz_uart import EXIT, FLASH, SP, build_machine, load, read_symbols, store


ROOT = apc.ROOT
WORK = ROOT / 'build/goz-g2t-irq-org'
NAME = 'G2TOrgProbe'
TARGET = 'STM32F767ZI'
SNAPSHOTS = ROOT / 'legacy-snapshots/autonomy-20261206'
LISTING = ROOT / 'legacy-snapshots/listings-20261207/GOZ-G2T/G2T.lst'
LISTING_SHA = '9cebe94e59c60c73b8033037ae415f4adb9d91f30dd24c7f29d828693bed2031'
TIM1_BODY, TIM1_VECTOR = 0x08001000, 41
TIM1_SR, TIM1_CNT = 0x40010010, 0x40010024


def probe_sources(folder, org=TIM1_BODY, second=None):
    main = write(folder / (NAME + '.mpas'),
                 f'program {NAME}; uses uDriveFunSEW; begin while true do; end.')
    extra = '' if second is None else f'''
procedure TIM3(); iv IVT_INT_TIM3; ics ICS_AUTO; org ${second:08X};
begin inc(Calls); end;
'''
    unit = write(folder / 'uDriveFunSEW.mpas', f'''unit uDriveFunSEW;
var arWheel: array[0..3] of word;
implementation
var Calls, LastDir : dword;
procedure Observe(var Wheel: word; Direction: byte);
begin inc(Calls); LastDir := Direction; Wheel := Wheel + 1; end;
procedure TIM1(); iv IVT_INT_TIM1_UP_TIM10; ics ICS_AUTO; org 0x{org:08X};
begin
  if (Read32($40010010) and 1) <> 0 then begin
    Observe(arWheel[0], byte((Read32($40010024) shr 6) and 1));
    Write32($40010010, Read32($40010010) and not dword(1));
  end;
end;
{extra}
end.
''')
    return main, unit


def compile_probes():
    program, unit = probe_sources(WORK/'inputs')
    for profile in ('debug', 'release'):
        apc.build(program, [unit], WORK/profile, profile, target=TARGET)
    program, unit = probe_sources(WORK/'inputs-two', second=0x08001080)
    folder = WORK/'two'
    result = apc.build(program, [unit], folder, 'release', target=TARGET)
    symbols = read_symbols(folder/(NAME + '.symbols.txt'))
    for binding in result['interruptBindings']:
        assert symbols[binding['symbol']] == binding['orgAddress']
    for case, org, second, diagnostic in (
        ('boot-conflict', 0x080001F8, None, 'overlapping interrupt ORG placement'),
        ('handler-conflict', TIM1_BODY, TIM1_BODY + 4, 'overlapping interrupt ORG placement'),
        ('past-flash', 0x081FFFFC, None, 'flash'),
    ):
        program, unit = probe_sources(WORK/('input-' + case), org=org, second=second)
        folder = WORK/case
        try:
            apc.build(program, [unit], folder, 'release', target=TARGET)
        except RuntimeError as error:
            assert diagnostic in str(error), error
            assert not (folder/'build-result.json').exists()
            print(case, 'rejected by the linker', flush=True)
        else:
            raise AssertionError((case, 'wrongly accepted'))


def snapshot_cutoff(fixes=(), *, dtcm_layout=None):
    project = SNAPSHOTS/'GOZ-G2T/G2T.mppar'
    bindings = json.loads((ROOT/'reports/include-dependencies.json').read_bytes())['bindings']
    includes = [ROOT / value for value in bindings['GOZ-G2T/G2T.mppar']]
    directories = (project.parent, SNAPSHOTS/'GOZ-Shuttle', *includes)
    for folder in directories:
        verify_snapshot(folder)

    class FrontendComplete(Exception):
        pass

    with patch('compat.rtl.ensure_compact_rtl', side_effect=FrontendComplete):
        try:
            apc.build(project, [], WORK/'frontend', 'release', include_dirs=includes,
                      fixes=('ether-address-copies', *fixes), dtcm_layout=dtcm_layout)
        except CompatibilityError as error:
            assert not (error.line == 51 and error.path.endswith('uDriveFunSEW.mpas')), error
            diagnostic = str(error).replace(str(project.parent), '$SNAPSHOT')
        except FrontendComplete:
            diagnostic = 'Frontend completed for all sources; ARM build disabled'
    for folder in directories:
        verify_snapshot(folder)
    return dict(sha256=hashlib.sha256(project.read_bytes()).hexdigest(), diagnostic=diagnostic)


def listing_reference():
    data = LISTING.read_bytes()
    assert hashlib.sha256(data).hexdigest() == LISTING_SHA
    source = data.decode('cp1251')
    start = source.index('uDriveFunSew_TIM1:')
    end = source.index('; end of uDriveFunSew_TIM1', start)
    assert re.search(r'^0x8001000\s+\[72\]\s+uDriveFunSew_TIM1\s*$', source, re.M)
    rows = re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)', source[start:end], re.M)
    data = bytearray()
    for address, opcode in rows:
        assert int(address, 16) == TIM1_BODY + len(data)
        digits = bytes.fromhex(opcode)
        data += b''.join(digits[i:i + 2][::-1] for i in range(0, len(digits), 2))
    assert len(data) == 72
    sr, cnt, wheel = struct.unpack_from('<III', data, 60)
    assert (sr, cnt) == (TIM1_SR, TIM1_CNT)
    begin_odom = source.index('_OdomIner:')
    callee = int(re.search(r'^0x([0-9A-Fa-f]+)', source[begin_odom:], re.M).group(1), 16)
    nvic = source[source.index('_Odometr_NVIC_IntEnable:'):source.index('L_end_Odometr_NVIC_IntEnable:')]
    assert re.search(r'NVIC_IntEnable\(IVT_INT_TIM1_UP_TIM10\);\s*\n.*MOVS\s+R0, #41', nvic)
    return bytes(data), callee, wheel


def run_case(image, entry, callee, wheel, status, count, offset, *, native=False):
    cpu = build_machine(image)
    if native:
        cpu.mem_write(callee, bytes.fromhex('7047'))   # Replace the downstream call only.
    start_sp = SP - offset
    cpu.reg_write(UC_ARM_REG_SP, start_sp)
    cpu.reg_write(UC_ARM_REG_R4, 0x11223344)
    store(cpu, TIM1_SR, status)
    store(cpu, TIM1_CNT, count)
    trace = []

    def memory(uc, access, address, width, value, _):
        assert address in (TIM1_SR, TIM1_CNT) and width == 4
        if access == UC_MEM_READ:
            trace.append(('read', address, load(uc, address)))
        else:
            trace.append(('write', address, value))

    def observe(uc, address, width, _):
        assert uc.reg_read(UC_ARM_REG_R0) == wheel
        trace.append(('call', uc.reg_read(UC_ARM_REG_R1)))

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, memory, begin=TIM1_SR, end=TIM1_CNT + 3)
    cpu.hook_add(UC_HOOK_CODE, observe, begin=callee, end=callee)
    if not native:
        def aligned_body(uc, address, width, _):
            assert uc.reg_read(UC_ARM_REG_SP) % 8 == 0
        cpu.hook_add(UC_HOOK_CODE, aligned_body, begin=TIM1_BODY, end=TIM1_BODY)
    cpu.emu_start(entry | 1, EXIT, count=2000)
    assert cpu.reg_read(UC_ARM_REG_PC) == EXIT and cpu.reg_read(UC_ARM_REG_SP) == start_sp
    assert cpu.reg_read(UC_ARM_REG_R4) == 0x11223344
    return trace, load(cpu, TIM1_SR)


def profiles():
    raw, native_call, native_wheel = listing_reference()
    native_image = bytes(TIM1_BODY-FLASH) + raw
    evidence = {}
    for profile in ('debug','release'):
        folder = WORK/profile
        image = (folder/(NAME + '.bin')).read_bytes()
        symbols = read_symbols(folder/(NAME + '.symbols.txt'))
        assert symbols['APC_ISR_41'] == TIM1_BODY
        assert symbols['g_vectors'] == FLASH
        vector, = struct.unpack_from('<I', image, TIM1_VECTOR * 4)
        assert vector == symbols['APC_ENTRY_41'] | 1
        assert struct.unpack_from('<I', image, 4)[0] == symbols['_START'] | 1
        prepare_image(image,get_target(TARGET),flash_base=FLASH,stop_before=symbols['PASCALMAIN'])
        callee, = (value for label, value in symbols.items() if label.startswith('UDRIVEFUNSEW_$$_OBSERVE$'))
        wheel = symbols['U_$UDRIVEFUNSEW_$$_ARWHEEL']
        cases = itertools.product((0,1,0xF0,0xFFFFFFFF),(0,0x3F,0x40,0xFFFFFFFF),(0,4))
        for index, (status,count,offset) in enumerate(cases,1):
            native = run_case(native_image,TIM1_BODY,native_call,native_wheel,status,count,offset,native=True)
            actual = run_case(image,vector,callee,wheel,status,count,offset)
            trace = [('read',TIM1_SR,status)]
            if status & 1:
                trace += [('read',TIM1_CNT,count),('call',(count >> 6) & 1),
                          ('read',TIM1_SR,status),('write',TIM1_SR,status & ~1)]
            expected = (trace,status & ~1)
            assert actual == expected == native, (status,count,offset,actual,native)
        evidence[profile] = dict(cases=index, bytes=len(image), vector=hex(vector),
                                 linkedBody=hex(TIM1_BODY), sha256=hashlib.sha256(image).hexdigest())
    return evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compile', action='store_true', help='Build isolated probes and real linker rejection cases')
    parser.add_argument('--frontend-only', action='store_true', help='Inspect the full snapshot without compiling')
    args = parser.parse_args()
    if args.frontend_only:
        print(json.dumps(snapshot_cutoff(), ensure_ascii=False))
        return
    if args.compile:
        compile_probes()
    print(json.dumps(dict(profileResults=profiles(), project=snapshot_cutoff()), indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
