"""Verify the shared GozStend mode reply, packet guard, and timer call order."""

from functools import reduce
from itertools import product
import json
from operator import xor
from unittest.mock import patch

from compat.fixes import GOZ_TELEMETRY_SHA256, prepare_fixed_sources
import run_goz_f401_pack_telemetry as packing
import run_goz_f401_pwm_cases as pwm
import run_goz_f401_tim3 as tim3
from run_systick_legacy import sha
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_ARM_REG_SP)


ROOT = tim3.ROOT
WORK = ROOT / 'build/parallel-f401-size/mode-reply'
TARGET = tim3.TARGET
FIX = 'goz-share-mode-reply'
ENTRY = 'DEV1585_$$_TRANSDEV1585DATA$BYTE'
SEND = packing.SEND
TIMER = 'UTIM3DMA401_$$_SETREGTIMER$LONGWORD'
MODES = (*tim3.MODES, 0xA55A0109)


def frame(mode, good_crc):
    payload = b'\x04\x06' + mode.to_bytes(4, 'little')
    checksum = reduce(xor, payload) ^ int(not good_crc)
    return b'$R<' + payload + bytes([checksum])


def trace_replies(image):
    data = image.read_bytes()
    symbols = tim3.full.symbols_at(image.with_suffix('.symbols.txt'))
    stop = symbols['PASCALMAIN']
    cpu, _ = tim3.full.adxl.prepare_image(data, TARGET, flash_base=TARGET.flash_base, stop_before=stop)
    stack = cpu.reg_read(UC_ARM_REG_SP)
    initialized = bytes(cpu.mem_read(TARGET.ram_base, TARGET.ram_bytes))
    events = []
    pending = []

    def sent(uc, address, width, _):
        pointer = uc.reg_read(UC_ARM_REG_R0)
        size = uc.reg_read(UC_ARM_REG_R1)
        events.append(('send', bytes(uc.mem_read(pointer, size)).hex()))
        pending.append(uc.reg_read(UC_ARM_REG_LR))
        uc.emu_stop()

    def timer(uc, address, width, _):
        events.append(('timer', uc.reg_read(UC_ARM_REG_R0)))
        pending.append(uc.reg_read(UC_ARM_REG_LR))
        uc.emu_stop()

    cpu.hook_add(UC_HOOK_CODE, sent, begin=symbols[SEND], end=symbols[SEND])
    cpu.hook_add(UC_HOOK_CODE, timer, begin=symbols[TIMER], end=symbols[TIMER])

    def receive(byte):
        cpu.reg_write(UC_ARM_REG_SP, stack)
        cpu.reg_write(UC_ARM_REG_LR, stop | 1)
        cpu.reg_write(UC_ARM_REG_R0, byte)
        pc = symbols[ENTRY]
        while pc != stop:
            cpu.emu_start(pc | 1, stop, count=20000)
            if pending:
                pc = pending.pop() & ~1
                for register in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3):
                    cpu.reg_write(register, 0xA5A50000)
            else:
                pc = cpu.reg_read(UC_ARM_REG_PC)
                assert pc == stop
        assert cpu.reg_read(UC_ARM_REG_SP) == stack

    replies = []
    for mode, good_crc in product(MODES, (True, False)):
        cpu.mem_write(TARGET.ram_base, initialized)
        events.clear()
        for byte in frame(mode, good_crc):
            receive(byte)
        known_mode = mode in tim3.MODES[:12]
        if good_crc:
            kinds = [event[0] for event in events]
            assert kinds == ['send'] * (1 + known_mode) + ['timer'], (mode, events)
            assert events[-1][1] == mode
            formatted = bytes.fromhex(events[-2][1])
            assert len(formatted) == 51 and formatted.startswith(f'Val: {mode:08X}\r\n\0'.encode('ascii'))
            if known_mode:
                packet = bytes.fromhex(events[0][1])
                assert packet[:3] == b'$R>' and packet[4] == 6 and packet.endswith(b'\r\n')
                crc_index = 5 + packet[3]
                assert packet[crc_index] == reduce(xor, packet[3:crc_index])
        else:
            assert not events, events
        assert cpu.mem_read(symbols['U_$DEV1585_$$_STATE'], 1) == b'\0'
        replies.append({'mode': f'{mode:08X}', 'validCrc': good_crc, 'events': list(events)})
    return replies


def sender_stats(folder):
    report = json.loads((folder / 'build-statistics.json').read_bytes())
    routines = {r['name']: r for r in report['functions']}
    entry = routines[ENTRY]
    return {'flashBytes': report['memory']['flashUsed'], 'instructionBytes': entry['instructionBytes'],
            'sendSites': sum(site.get('target') == routines[SEND]['address'] for site in entry['calls'])}


def main():
    native = json.loads((ROOT / 'reports/goz-f401-native-debug.json').read_bytes())
    inputs = ROOT / native['runPath'] / 'inputs'
    for name, digest in native['sourceHashes'].items():
        assert sha(inputs / name) == digest
    source = inputs / 'Dev1585.mpas'
    original = source.read_bytes().decode('cp1251')
    (prepared,), late, applied = prepare_fixed_sources([source], [original], [packing.FIX, FIX])
    assert not late and [item['id'] for item in applied] == [packing.FIX, FIX]
    assert all(item['sha256'] == GOZ_TELEMETRY_SHA256 for item in applied)
    assert list(map(len, original.splitlines(keepends=True))) == list(map(len, prepared.splitlines(keepends=True)))

    previous = json.loads((ROOT / 'reports/goz-f401-pack-telemetry.json').read_bytes())
    baseline = {row['profile']: row for row in previous['profiles']}
    with patch.object(tim3, 'WORK', WORK):
        profiles = tim3.compare_images(tim3.BASELINE, inputs / 'F401.mppar',
                                       extra_fixes=[pwm.FIX, packing.FIX, FIX])
    for result in profiles:
        profile = result['profile']
        original = baseline[profile]
        before = packing.WORK / 'optimized' / profile / 'MyProject.bin'
        after = WORK / profile / 'MyProject.bin'
        assert sha(before) == original['imageSha256'] and sha(after) == result['imageSha256']
        assert result['traceSha256'] == original['traceSha256']
        assert result['staticRamBytes'] == original['staticRamBytes']
        old, new = sender_stats(before.parent), sender_stats(after.parent)
        assert old['flashBytes'] > new['flashBytes']
        assert old['instructionBytes'] > new['instructionBytes']
        assert old['sendSites'] - new['sendSites'] == 11, (old, new)
        replies = trace_replies(after)
        assert replies == trace_replies(before)
        assert packing.trace_packets(before) == packing.trace_packets(after)
        result.pop('beforeFlashBytes')
        result.update(previous={'sha256': sha(before), **old}, statistics=new,
                      verifiedRequests=len(replies), replies=replies)
        print(profile, old, '->', new, len(replies), 'requests', flush=True)
    report = {'status': 'passed', 'hardwareAccessed': False,
              'fix': FIX, 'sourceSha256': GOZ_TELEMETRY_SHA256, 'profiles': profiles}
    (ROOT / 'reports/goz-f401-mode-reply.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
