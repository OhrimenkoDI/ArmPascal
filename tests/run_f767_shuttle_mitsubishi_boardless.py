"""Compare the GOZ-Shuttle Mitsubishi display and parser against the archived BIN."""

import argparse
import hashlib
import itertools
import json
import re
from pathlib import Path

import apc
from compat.corpus import sha, verify_snapshot
from run_f767_goz_uart import FLASH, SP, read_symbols, store
from run_f767_shuttle_mitsubishi_conversions import monitor
from run_f767_shuttle_pwm import EXPECTED, LISTING, REFERENCE, SNAPSHOT, TARGET
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
                               UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_XPSR,
                               UC_CPU_ARM_CORTEX_M7)


WORK = apc.ROOT / 'build/f767-shuttle-mitsubishi-boardless'
RELEASE = apc.ROOT / 'build/goz-shuttle-arm/release'
MITSUBISHI_SOURCE = SNAPSHOT / 'Mitsubishi/uMitsubishi.mpas'
SCRATCH = 0x2007F000
EXIT = FLASH + TARGET.flash_bytes - 16
RECORD_SIZE = 200
SLOT_BYTES = 31
COLOR_OFFSET = 188
STATUS_WORD = 0x2000F024
MAINVAR = 0x2000F000
CRC_ERROR_OFFSET = 362
STATUS_BITS = (0, 10, 2, 3, 5, 7, 15, 8)
NATIVE = {
    'table': 0x0801A800, 'display': 0x2000EAD0, 'display_call': 0x08003F60,
    'checksum_call': 0x08003C50, 'receive_call': 0x08009EEC,
    'receive_buffer': 0x2000EA85, 'last_cycle': 0x2000EAB8, 'receive_state': 0x2000EAA4,
    'receive_views': (0x2000EAB4, 0x2000EAB0, 0x2000EAAC, 0x2000EAA8),
    'timers': (0x2000E9C2, 0x2000E9C4, 0x2000E9C6),
}


def candidate_layout(symbols):
    return {
        'table': symbols['TC_$UMITSUBISHI_$$_CMESSAGE'],
        'display': symbols['U_$UMITSUBISHI_$$_DISPLAYDATA'],
        'display_call': symbols['UMITSUBISHI_$$_DISTSETTEXTCOLOR$BYTE$array_of_BYTE$WORD'],
        'checksum_call': symbols['UMITSUBISHI_$$_CALCRCFORBUFDATA$array_of_BYTE$BYTE'],
        'receive_call': symbols['UMITSUBISHI_$$_TRANSMITDATA$BYTE'],
        'receive_buffer': symbols['U_$UMITSUBISHI_$$_MITBUF'],
        'last_cycle': symbols['U_$UMITSUBISHI_$$_LASTCYCLE'],
        'receive_state': symbols['U_$UMITSUBISHI_$$_STATE'],
        'receive_views': tuple(symbols[f'U_$UMITSUBISHI_$$_MITDATA{width}'] for width in (0, 4, 8, 12)),
        'timers': tuple(symbols[f'U_$UPERF_$$_{name}'] for name in ('TIMERLEFTUZ','TIMERRIGHTUZ','TIMERLIFTUZ0')),
    }


def machine(image):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(FLASH, TARGET.flash_bytes)
    cpu.mem_map(0x20000000, 0x80000)
    cpu.mem_map(0xE000E000, 0x2000)
    cpu.mem_write(FLASH, image)
    store(cpu, 0xE000ED88, 0x00F00000)
    return cpu


def invoke(cpu, entry, args, stop=EXIT):
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    cpu.reg_write(UC_ARM_REG_SP, SP)
    cpu.reg_write(UC_ARM_REG_LR, EXIT | 1)
    for register, value in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args):
        cpu.reg_write(register, value)
    cpu.emu_start(entry | 1, stop, count=5000)
    assert cpu.reg_read(UC_ARM_REG_PC) == stop, (hex(entry), args)
    if stop == EXIT:
        assert cpu.reg_read(UC_ARM_REG_SP) == SP


def source_rows():
    text = MITSUBISHI_SOURCE.read_bytes().decode('cp1251')
    start = re.search(r"(?i)\bcmessage\s*:\s*array\[0\.\.15\]\s*of\s*string\[30\]\s*=\s*\(", text)
    assert start
    table = text[start.end():text.index(');', start.end())]
    rows = re.findall(r"(?m)^\s*'([^'\r\n]*)'\s*,?", table)
    assert len(rows) == 16 and all(len(row) < SLOT_BYTES for row in rows)
    return [row.encode('cp1251') for row in rows]


def check_table(cpu, address, rows):
    expected = b''.join(row.ljust(SLOT_BYTES, b'\0') for row in rows)
    observed = bytes(cpu.mem_read(address, len(expected)))
    assert observed == expected
    return {'rows': len(rows), 'bytes': len(expected), 'sha256': hashlib.sha256(observed).hexdigest()}


def check_display(cpu, layout, rows, *, candidate):
    display = layout['display']
    fill = b'\xA5' * (RECORD_SIZE+2)
    digest = hashlib.sha256()
    sample_rows = [bytes(32+(i*11+length)%224 for i in range(length)) for length in range(SLOT_BYTES)]
    cases = itertools.product((0,1,2,3,4,5,6,7,255), sample_rows + rows, (0,0x0753,0xFFFF))
    count = 0
    for slot, row, color in cases:
        cpu.mem_write(display-1, fill)
        cpu.mem_write(SCRATCH, row+b'\0')
        expected = bytearray(fill)
        if 1 <= slot <= 6:
            text_offset = 2 + (slot-1)*SLOT_BYTES
            color_offset = 1 + COLOR_OFFSET + (slot-1)*2
            expected[text_offset:text_offset+len(row)+1] = row+b'\0'
            expected[color_offset:color_offset+2] = color.to_bytes(2, 'little')
        args = (slot, SCRATCH, len(row), color) if candidate else (slot, SCRATCH, color)
        invoke(cpu, layout['display_call'], args)
        observed = bytes(cpu.mem_read(display-1, len(fill)))
        assert observed == expected, (slot, row.hex(), color)
        assert bytes(cpu.mem_read(SCRATCH, len(row)+1)) == row+b'\0'
        count += 1
        digest.update(observed)
    return {'cases': count, 'digest': digest.hexdigest()}


def check_checksum(cpu, layout, *, candidate):
    digest = hashlib.sha256()
    count = 0
    for capacity in (15, 19, 26, 41):
        for last in range(capacity-2):
            for seed in (0,1,99,255):
                sample = bytes((seed + 29*i) & 255 for i in range(capacity))
                expected = bytearray(b'\xB5'+sample+b'\x5B')
                expected[last+2:last+4] = f'{sum(sample[1:last+1]) & 255:02X}'.encode('ascii')
                cpu.mem_write(SCRATCH-1, b'\xB5'+sample+b'\x5B')
                args = (SCRATCH, capacity-1, last) if candidate else (SCRATCH, last)
                invoke(cpu, layout['checksum_call'], args)
                observed = bytes(cpu.mem_read(SCRATCH-1, capacity+2))
                assert observed == expected, (capacity,last,seed)
                count += 1
                digest.update(observed)
    return {'cases': count, 'digest': digest.hexdigest()}


def check_status(cpu, layout):
    receive = layout['receive_buffer']
    for address in layout['receive_views']:
        store(cpu, address, receive)
    monitored = monitor(cpu, STATUS_WORD, STATUS_WORD+3)
    watches = {}
    digest = hashlib.sha256()
    error = MAINVAR + CRC_ERROR_OFFSET
    samples = (0, 0xFFFFFFFF, 0x400, 0x2005, 0x812A, 0x80000000, 0xA2453910, 0xFE12)
    cases = itertools.product((0,1,2), samples, ('A','a','X'), (False,True), (False,True))
    count = 0
    for channel, word, ack, wrong_address, wrong_checksum in cases:
        cpu.mem_write(receive, b'\0'*31)
        cpu.mem_write(error, b'\xA9')
        store(cpu, layout['last_cycle'], 358*channel)
        initial = 0x8FA569DA ^ (channel*0x0011170C)
        store(cpu, STATUS_WORD, initial)
        timer_seeds = (0xA501,0xB602,0xC703)
        for address, seed in zip(layout['timers'], timer_seeds):
            cpu.mem_write(address, seed.to_bytes(2, 'little'))
        address = 4 if wrong_address else channel+1
        payload = f'{address}{ack}{word:08X}'.encode('ascii')+b'\x03'
        checksum = (sum(payload) + wrong_checksum) & 255
        frame = b'\x02'+payload+f'{checksum:02X}'.encode('ascii')
        updates_status = ack in ('A','a') and not (wrong_address or wrong_checksum)
        packed = sum(((word >> bit) & 1) << index for index,bit in enumerate(STATUS_BITS))
        mask = 0xFF << (8*channel)
        expected = ((initial & ~mask) | (packed << (8*channel))) if updates_status else initial
        monitored.clear()
        for i, byte in enumerate(frame):
            invoke(cpu, layout['receive_call'], (byte,))
            if i < len(frame)-1:
                assert not monitored
        expected_trace = []
        if updates_status:
            previous = initial
            for index, bit in enumerate(STATUS_BITS, start=8*channel):
                expected_trace.append(('read', 0, 4, previous.to_bytes(4, 'little').hex()))
                previous = (previous & ~(1 << index)) | (((word >> bit) & 1) << index)
                expected_trace.append(('write', 0, 4, previous.to_bytes(4, 'little').hex()))
        assert monitored == expected_trace, (frame, monitored, expected_trace)
        transfers = len(expected_trace)//2
        accesses = f'{transfers} reads, {transfers} writes'
        watches[accesses] = watches.get(accesses, 0)+1
        assert bytes(cpu.mem_read(STATUS_WORD, 4)) == expected.to_bytes(4, 'little'), (frame, hex(expected))
        for index,timer in enumerate(layout['timers']):
            new_timer = 100 if updates_status and index==channel else timer_seeds[index]
            assert bytes(cpu.mem_read(timer, 2)) == new_timer.to_bytes(2, 'little'), (frame, index)
        assert bytes(cpu.mem_read(error, 1)) == bytes((0xA9+wrong_checksum,)), frame
        assert bytes(cpu.mem_read(layout['receive_state'], 1)) == b'\xFF', frame
        count += 1
        digest.update(expected.to_bytes(4, 'little')+bytes((0xA9+wrong_checksum,)))
    return {'cases':count, 'digest':digest.hexdigest(), 'statusWordTraceCounts':watches}


def check_bounded_display(cpu, layout, halt):
    display = layout['display']
    fill = b'\xA9'*(RECORD_SIZE+2)
    trace = monitor(cpu, display-1, display+RECORD_SIZE)
    for row in (b'P'*31+b'\0', b'P'*30):
        cpu.mem_write(display-1, fill)
        cpu.mem_write(SCRATCH, row)
        trace.clear()
        invoke(cpu, layout['display_call'], (6, SCRATCH, len(row)-1, 0x4930), halt)
        assert cpu.reg_read(UC_ARM_REG_R0) == 201
        assert bytes(cpu.mem_read(display-1, len(fill))) == fill and not trace
    return 2


def exercise(image, layout, rows, *, candidate=False):
    cpu = machine(image)
    return {
        'table': check_table(cpu, layout['table'], rows),
        'display': check_display(cpu, layout, rows, candidate=candidate),
        'checksum': check_checksum(cpu, layout, candidate=candidate),
        'receive': check_status(cpu, layout),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-only', action='store_true')
    parser.add_argument('--release', type=Path, default=RELEASE)
    options = parser.parse_args()
    snapshot = verify_snapshot(SNAPSHOT)
    assert sha(REFERENCE) == EXPECTED['bin'] and sha(LISTING) == EXPECTED['lst']
    rows = source_rows()
    native = exercise(REFERENCE.read_bytes(), NATIVE, rows)
    artifacts = {'archiveSha256':EXPECTED['bin'], 'archiveListingSha256':EXPECTED['lst'],
                 'native':native}
    print('mPARM', *(f'{name}={item.get("cases",item.get("bytes"))}' for name,item in native.items()), flush=True)
    if not options.native_only:
        folder = options.release
        binary = folder/'G3D.bin'
        assert (folder/'G3D.elf').is_file()
        result = json.loads((folder/'build-result.json').read_text(encoding='utf-8'))
        assert result['status']=='passed' and result['target']==TARGET.name and result['profile']=='release'
        assert result['sha256']==sha(binary)
        symbols = read_symbols(folder/'G3D.symbols.txt')
        layout = candidate_layout(symbols)
        image = binary.read_bytes()
        observed = exercise(image, layout, rows, candidate=True)
        for key in ('table','display','checksum'):
            assert observed[key] == native[key], key
        for key in ('digest','cases'):
            assert observed['receive'][key] == native['receive'][key], 'receive'
        checked_bounds = check_bounded_display(machine(image), layout, symbols['SYSTEM_$$_HALT$LONGINT'])
        artifacts['release'] = {'sha256':result['sha256'], 'flashBytes':len(image),
                                'boundedDisplayCases':checked_bounds, **observed}
        print('ARM Pascal Release', len(image), 'B', 'bounded display', checked_bounds, flush=True)
    assert snapshot==verify_snapshot(SNAPSHOT)
    assert sha(REFERENCE) == EXPECTED['bin'] and sha(LISTING) == EXPECTED['lst']
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK/'results.json').write_text(json.dumps(artifacts, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
