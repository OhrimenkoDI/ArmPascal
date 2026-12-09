"""Compare archived and ARM Pascal track-distance updates in both routines."""

import argparse
import itertools
import struct
from unittest.mock import patch

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import (UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC,
                               UC_ARM_REG_FPSCR, UC_ARM_REG_PC)

import apc
from audit_goz_shuttle_arpr import ARRAY, FILES, module
from compat import goz_shuttle_primitive_with as bridge, goz_window_compile_with as existing
from compat.corpus import sha
from run_f767_goz_uart import EXIT, build_machine, read_symbols
from run_goz_shuttle_primitive_with import record
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/f767-shuttle-track-with'
NATIVE = {
    1: (0x08008098, 0x080080FC, (0x08008104, 0x0800810C)),
    2: (0x08002FD4, 0x08003038, (0x08003048, 0x08003050)),
}
TRACK = 0x2000B934
COUNT = 1024
STRIDE = 56
LENGTH = 44
DISTANCE = 48
STATE_SIZE = 60
PROGRAM = 'P$SHUTTLETRACKPROBE'
VALUES = ((0.0, 0.0, 0.0), (1.25, 16.5, 17.75), (8.5, -2.0, 6.5),
          (-2048.0, 2048.0, 0.0), (32768.0, 0.015625, 32768.015625),
          (2.0**-120, 2.0**-121, 3.0*2.0**-121))


def real32(value):
    return struct.pack('<f', value)


def fixture():
    _, track, lighthouse, _ = FILES
    original = module(track)
    code = ['program ShuttleTrackProbe;', 'type',
            record(lighthouse.read_bytes().decode('cp1251'), 'tPrimitive'),
            record(track.read_bytes().decode('cp1251'), 'tTrackState'),
            f'var arPr:array[0..{COUNT-1}] of tPrimitive; TrSt:tTrackState;']
    for number, (start, scope) in enumerate(bridge.track_verified_scopes(original).items(), 1):
        last = scope.end + 10
        assert original.keys[scope.end+2:last] == 'inc ( trst . primcount ) ; end'.split()
        block = ' '.join(t.text for t in original.tokens[start:last-1])
        code.extend([f'procedure Probe{number};', 'begin', block, 'end;'])
    init = bridge.track_init_scope(original)
    block = ' '.join(t.text for t in original.tokens[init.start:init.end+2])
    code.extend(['procedure TrackInit();', 'begin', block, 'end;'])
    code += ['begin', '  Probe1; Probe2; TrackInit;', '  while true do;', 'end.']
    path = WORK / 'inputs/ShuttleTrackProbe.mpas'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes('\n'.join(code).replace('\r\n', '\n').replace('\n', '\r\n').encode('cp1251'))
    return path


def check_case(image, symbols, number, index, values):
    if symbols is None:
        start, stop, _ = NATIVE[number]
        track, array = TRACK, ARRAY
    else:
        start, stop = symbols[f'{PROGRAM}_$$_PROBE{number}'], EXIT
        track = symbols[f'U_${PROGRAM}_$$_TRST']
        array = symbols[f'U_${PROGRAM}_$$_ARPR']
    cpu = build_machine(image, symbols)
    cpu.reg_write(UC_ARM_REG_C1_C0_2, 0xF00000)
    cpu.reg_write(UC_ARM_REG_FPEXC, 1 << 30)
    cpu.reg_write(UC_ARM_REG_FPSCR, 0x00C00000)
    original = bytearray(b'\xa7' * (STRIDE * COUNT))
    previous = (index-1) * STRIDE
    state_before = struct.pack('<I', index) + b'\xa7' * (STATE_SIZE-4)
    distance, length, expected = map(real32, values)
    if index:
        original[previous+LENGTH:previous+DISTANCE+4] = length + distance
    cpu.mem_write(array, bytes(original))
    cpu.mem_write(track, state_before)
    events = []

    def access(core, operation, address, width, value, _):
        read = operation == UC_MEM_READ
        if read:
            value = int.from_bytes(core.mem_read(address, width), 'little')
        offset = 'count' if address == track else address-array
        events.append(('read' if read else 'write', offset, width, value))

    for begin, end in ((track, track+STATE_SIZE-1), (array, array+len(original)-1)):
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, access, begin=begin, end=end)
    cpu.emu_start(start | 1, stop, count=2000)
    assert cpu.reg_read(UC_ARM_REG_PC) == stop
    offset = STRIDE*index + DISTANCE
    result = expected if index else real32(0.0)
    original[offset:offset+4] = result
    assert bytes(cpu.mem_read(array, len(original))) == original
    assert bytes(cpu.mem_read(track, STATE_SIZE)) == struct.pack('<I', index+1) + state_before[4:]
    result_word, length_word, distance_word = (int.from_bytes(data, 'little') for data in (result, length, distance))
    assert [event for event in events if event[0] == 'write'] == [
        ('write', offset, 4, result_word), ('write', 'count', 4, index+1)]
    count_reads = 0
    geometry = []
    for op, place, size, value in events:
        if op != 'read':
            continue
        assert size == 4
        if place == 'count':
            assert value == index
            count_reads += 1
        else:
            geometry.append((place-previous, value))
    assert sorted(geometry) == ([(LENGTH, length_word), (DISTANCE, distance_word)] if index else [])
    return len(events), count_reads, tuple(place for place, _ in geometry)


def check_init(image, symbols):
    start = symbols[f'{PROGRAM}_$$_TRACKINIT']
    track = symbols[f'U_${PROGRAM}_$$_TRST']
    expected = struct.pack('<Iffff', 0, 0.0, 0.0, 1.0, 0.0)
    expected_writes = [(offset, 4, struct.unpack_from('<I', expected, offset)[0])
                       for offset in range(0, len(expected), 4)]
    for seed in (0xA7, 0x5C):
        cpu = build_machine(image, symbols)
        cpu.reg_write(UC_ARM_REG_C1_C0_2, 0xF00000)
        cpu.reg_write(UC_ARM_REG_FPEXC, 1 << 30)
        before = bytes([seed])*STATE_SIZE
        cpu.mem_write(track, before)
        writes = []

        def access(_core, _operation, address, width, value, _):
            writes.append((address-track, width, value))

        cpu.hook_add(UC_HOOK_MEM_WRITE, access, begin=track, end=track+STATE_SIZE-1)
        cpu.emu_start(start | 1, EXIT, count=2000)
        assert cpu.reg_read(UC_ARM_REG_PC) == EXIT
        assert bytes(cpu.mem_read(track, STATE_SIZE)) == expected+before[len(expected):]
        assert writes == expected_writes
    return expected_writes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse', action='store_true')
    args = parser.parse_args()
    source = fixture()
    cases = list(itertools.product(NATIVE, (0, 1, 2, 511, COUNT-1), VALUES))
    listing = native(NATIVE)
    old = {check_case(listing, None, *case) for case in cases}
    print('mPARM', len(cases), sorted(old))
    for profile in ('debug', 'release'):
        out = WORK / 'arm' / profile
        if not args.reuse:
            def fixture_scopes(modules, _, target):
                assert target == bridge.TARGET
                probe, = (m for m in modules if m.path == str(source))
                init = bridge.track_init_scope(probe)
                return {probe.path: {**bridge.track_verified_scopes(probe), init.start: init}}

            with patch.object(existing, 'verify_project', fixture_scopes):
                apc.build(source, [], out, profile, target=bridge.TARGET)
        binary = out / (source.stem + '.bin')
        symbols = read_symbols(out / (source.stem + '.symbols.txt'))
        image = binary.read_bytes()
        observations = {check_case(image, symbols, *case) for case in cases}
        print(profile, len(cases), sorted(observations), sha(binary))
        print(profile, 'TrackInit', check_init(image, symbols))


if __name__ == '__main__':
    main()
