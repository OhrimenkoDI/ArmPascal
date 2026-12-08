"""Compare the F401 HX711 wire frame and exercise bounded fast string append."""

import argparse
import json
import random
import re
import struct
from unittest.mock import patch

import apc
import run_goz_f401_mode_reply as mode_reply
import run_goz_f401_pack_telemetry as packing
import run_goz_f401_pwm_cases as pwm
import run_goz_f401_real32 as real32
import run_goz_f401_tim3 as tim3
from run_strings import execute
from run_systick_legacy import sha
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_FPSCR, UC_ARM_REG_LR, UC_ARM_REG_PC,
                               UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP)


ROOT = tim3.ROOT
WORK = ROOT / 'build/parallel-f401-size/hx711-append'
BASE = mode_reply.WORK
ENTRY = 'UHX711_$$_HX711SEND'
SEND = packing.SEND
APPEND_PREFIX = 'MIKROSTRINGS_$$___APCCONCAT'
CHANNELS = '123UI'
TARGET = tim3.TARGET
MARKER = 0x600D0035


def make_native_sender(oracle):
    row = oracle['artifacts']['lst']
    listing = (ROOT / row['path']).read_text(encoding='cp1251')
    cpu, stop, _, address = real32.build_native_model(oracle)

    def entry(name):
        return int(re.search(rf'^_{name}:\n(?:;[^\n]*\n)*0x(\w+)', listing, re.M)[1], 16)

    sender = entry('HX711Send')
    end = int(re.search(r'^L_end_HX711Send:\n0x(\w+)', listing, re.M)[1], 16)
    routine = listing.split('\n_HX711Send:\n', 1)[1].split('; end of _HX711Send', 1)[0]
    stats = {'entryOffset': sender, 'epilogueOffset': end,
             'legacyCopies': len(re.findall(r'\bBL\s+___CS2S\+0', routine))}
    return cpu, stop, address, sender, entry('SendBufUSART1DMA2'), stats


def make_arm_sender(image):
    symbols = tim3.full.symbols_at(image.with_suffix('.symbols.txt'))
    cpu, stop, _, address = real32.build_arm_model(image.read_bytes(), symbols)
    return cpu, stop, address, symbols[ENTRY], symbols[SEND]


def samples():
    fixed = [
        ([0]*5, [0.0]*5),
        ([-8388608, 8388607, -1, -16777216, 16777215],
         [-0.00001, 0.00001, -0.5, 0.0295, -0.4288]),
        ([65536, 4660, 100000, 65535, -42], [1.0, -1.0, 1.25, 50.125, -254.75]),
        ([31, 32, 255, -256, -4096], [0.99999, 1.00001, -0.99999, -1.00001, 1e-10]),
    ]
    rng = random.Random(711)
    for _ in range(116):
        raw = [rng.randrange(-8388608, 8388608) for _ in range(3)]
        raw += [rng.randrange(-16777216, 16777216) for _ in range(2)]
        scaled = [raw[0]*2.25e-9, -raw[1]*2.25e-9, -raw[2]*2.25e-9,
                  -raw[3]*3.07598e-6+0.0295, raw[4]*0.0000151209-0.4288]
        fixed.append((raw, scaled))
    return fixed


def capture(model, values):
    cpu, stop, address, sender, dma = model
    stack = cpu.reg_read(UC_ARM_REG_SP)
    initial = bytes(cpu.mem_read(TARGET.ram_base, TARGET.ram_bytes))
    flags = 0x30000000
    cpu.mem_map(flags, 0x1000)
    cpu.mem_write(flags, bytes.fromhex('e1ee100a7047'))  # vmsr FPSCR,r0; bx lr
    events = []

    def sent(uc, _pc, _size, _):
        pointer = uc.reg_read(UC_ARM_REG_R0)
        length = uc.reg_read(UC_ARM_REG_R1)
        assert pointer == address('h', 'str4')
        events.append((bytes(uc.mem_read(pointer, length+1)), uc.reg_read(UC_ARM_REG_LR)))
        uc.emu_stop()

    cpu.hook_add(UC_HOOK_CODE, sent, begin=dma, end=dma)
    results = []
    for raw, scaled in values:
        cpu.mem_write(TARGET.ram_base, initial)
        cpu.mem_write(address('h', 'str1'), b'?'*251)
        cpu.mem_write(address('h', 'str4'), b'!'*251)
        for channel, integer, value in zip(CHANNELS, raw, scaled):
            cpu.mem_write(address('h', f'HX711Res{channel}'), struct.pack('<i', integer))
            cpu.mem_write(address('h', f'Tenzo{channel}'), struct.pack('<f', value))
        cpu.reg_write(UC_ARM_REG_R0, 0x00C00000)
        cpu.reg_write(UC_ARM_REG_LR, stop | 1)
        cpu.emu_start(flags | 1, stop, count=3)
        assert cpu.reg_read(UC_ARM_REG_FPSCR) & 0x00C00000 == 0x00C00000
        events.clear()
        cpu.emu_start(sender | 1, stop, count=100000)
        assert len(events) == 1
        frame, lr = events[0]
        cpu.emu_start(lr, stop, count=1000)
        assert cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == stack
        assert bytes(cpu.mem_read(address('h', 'str4')+len(frame), 251-len(frame))) == b'!'*(251-len(frame))
        prefix = ' '.join(f'{integer & 0xFFFFFFFF:08X}' for integer in raw).encode() + b'  '
        assert frame.startswith(prefix) and frame.endswith(b' \r\n\0')
        assert re.fullmatch(rb'-?\d+\.\d{5}( -?\d+\.\d{5}){4}', frame[len(prefix):-4]), frame
        results.append(frame.hex())
    return results


def statistics(image):
    report = json.loads((image.parent / 'build-statistics.json').read_bytes())
    names = {routine['address']: routine['name'] for routine in report['functions']}
    entry = next(routine for routine in report['functions'] if routine['name'] == ENTRY)
    targets = [names.get(call['target'], '') for call in entry['calls']]
    return {'flashBytes': report['memory']['flashUsed'], 'instructionBytes': entry['instructionBytes'],
            'concatSites': sum(name.startswith(APPEND_PREFIX) for name in targets),
            'appendSites': sum(name.startswith(APPEND_PREFIX+'APPEND') for name in targets),
            'dmaSites': targets.count(SEND)}


def verify_generic_bounds():
    cases = {
        'alias': ('8', "Dest:='AB'; Add(Dest,Dest); Results[0]:=Length(Dest);", b'ABAB \r\n\0', False),
        'partial_alias': ('8', "Dest:='A'; Dest[2]:=66; Dest[3]:=67; Dest[4]:=68; Dest[5]:=69; "
                          "Dest[6]:=0; Add(Dest,Input); Results[0]:=Length(Dest);", b'ABCDE \r\n\0', False),
        'destination': ('8', "Dest:='ABCDEFG'; Input:='X'; Add(Dest,Input);", b'ABCDEFG\0', True),
        'unterminated': ('8', "Dest:='AB'; for i:=0 to 8 do Input[i]:=65; Add(Dest,Input);", b'AB\0', True),
        'limit255': ('255', "for i:=0 to 126 do Dest[i]:=66; Dest[127]:=0; Add(Dest,Dest);", b'B'*127+b'\0', True),
    }
    outcomes = []
    for profile in ('release', 'debug'):
        for label, (capacity, body, expected, fails) in cases.items():
            source = WORK / 'bounds' / label / 'AppendProbe.mpas'
            source.parent.mkdir(parents=True, exist_ok=True)
            program = f"""program AppendProbe;
var Dest,Input:string[{capacity}]; Results:array[0..1] of dword; i:word;
procedure Add(var S,T:string[{capacity}]);
begin S:=S+T+' '+#13+#10; end;
begin Results[0]:=123; {body} Results[1]:=0x{MARKER:X}; while True do; end.
"""
            source.write_bytes(program.replace('\n','\r\n').encode('ascii'))
            folder = WORK / 'bounds' / label / profile
            built = apc.build(source, [], folder, profile, target='STM32G030F6')

            def alias_source(cpu, symbols):
                append = next(value for name, value in symbols.items()
                              if name.startswith(APPEND_PREFIX+'APPEND'))
                # Set the source of a legal open-array call to an overlapping
                # slice of the backing bytes, without changing its length.
                def overlap(uc, _pc, _size, _):
                    uc.reg_write(UC_ARM_REG_R2, uc.reg_read(UC_ARM_REG_R0)+2)
                cpu.hook_add(UC_HOOK_CODE, overlap, begin=append, end=append)

            configure = alias_source if label == 'partial_alias' else None
            values, cpu, symbols = execute(folder, source.stem, 1, MARKER, expect_halt=fails,
                                           configure=configure)
            assert values == [123 if fails else len(expected)-1]
            address = next(value for name, value in symbols.items() if name.endswith('_$$_DEST'))
            assert bytes(cpu.mem_read(address, len(expected))) == expected
            outcomes.append({'profile': profile, 'case': label, 'haltsBeforeWrite': fails,
                             'sha256': built['sha256']})
    return outcomes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline-only', action='store_true')
    args = parser.parse_args()
    native = json.loads((ROOT / 'reports/goz-f401-native-debug.json').read_bytes())
    inputs = ROOT / native['runPath'] / 'inputs'
    for name, digest in native['sourceHashes'].items():
        assert sha(inputs / name) == digest
    native_model = make_native_sender(native['runs'][0])
    data = samples()
    reference = capture(native_model[:5], data)
    baseline = {}
    report = json.loads((ROOT / 'reports/goz-f401-mode-reply.json').read_bytes())
    for row in report['profiles']:
        profile = row['profile']
        image = BASE / profile / 'MyProject.bin'
        assert sha(image) == row['imageSha256']
        frames = capture(make_arm_sender(image), data)
        assert frames == reference, next((i, bytes.fromhex(old), bytes.fromhex(new))
                                        for i, (old, new) in enumerate(zip(reference, frames)) if old != new)
        baseline[profile] = statistics(image)
        print(profile, 'matches all native frames', baseline[profile], flush=True)
    if args.baseline_only:
        print('native:', native_model[-1])
        return

    with patch.object(tim3, 'WORK', WORK):
        profiles = tim3.compare_images(tim3.BASELINE, inputs / 'F401.mppar',
                                      extra_fixes=[pwm.FIX, packing.FIX, mode_reply.FIX])
    for result in profiles:
        profile = result['profile']
        image = WORK / profile / 'MyProject.bin'
        before = BASE / profile / 'MyProject.bin'
        row = next(item for item in report['profiles'] if item['profile'] == profile)
        assert result['traceSha256'] == row['traceSha256']
        assert result['staticRamBytes'] == row['staticRamBytes']
        stats = statistics(image)
        assert stats['flashBytes'] < baseline[profile]['flashBytes']
        assert stats['appendSites'] == stats['concatSites'] == 10 and stats['dmaSites'] == 1, stats
        assert capture(make_arm_sender(image), data) == reference
        assert packing.trace_packets(before) == packing.trace_packets(image)
        assert mode_reply.trace_replies(before) == mode_reply.trace_replies(image)
        result.pop('beforeFlashBytes')
        result.update(previous=baseline[profile], statistics=stats)
    result = {'status': 'passed', 'hardwareAccessed': False, 'nativeListing': native_model[-1],
              'frameCount': len(reference), 'nativeFrames': reference, 'profiles': profiles,
              'boundsCases': verify_generic_bounds()}
    (ROOT / 'reports/goz-f401-hx711-append.json').write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
