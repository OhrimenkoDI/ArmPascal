"""Compare GozStend DMA interrupt handlers in two real linked ARM images."""
import argparse
import json
from pathlib import Path

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP

from run_goz_f401_tim3 import TARGET, VAR_PREFIX, full
from run_systick_legacy import sha


VALID_FLAGS = 0x0F7D0F7D
HANDLERS = {
    1: {2: (29, 16), 4: (31, 0), 5: (32, 6), 7: (63, 22)},
    2: {5: (84, 6), 7: (86, 22)},
}


def model(image):
    symbols = full.symbols_at(image.with_suffix('.symbols.txt'))
    stop = symbols['PASCALMAIN']
    cpu, _ = full.adxl.prepare_image(
        image.read_bytes(), TARGET, flash_base=TARGET.flash_base, stop_before=stop)
    return cpu, symbols, stop


def exercise(image, controller):
    cpu, symbols, stop = model(image)
    stack = cpu.reg_read(UC_ARM_REG_SP)
    dma_status = 0x40026000 + (controller - 1) * 0x400
    events = []
    steps = 0

    def read(address, width):
        return int.from_bytes(cpu.mem_read(address, width), 'little')

    def write(address, width, value):
        cpu.mem_write(address, value.to_bytes(width, 'little'))

    def observe(uc, access, address, width, value, _):
        assert width == 4, (hex(address), width)
        if 0x42000000 <= address < 0x43000000:
            offset = address - 0x42000000
            register = 0x40000000 + (offset // 32 & ~3)
            bit = (offset // 4) % 32
            word = read(register, 4)
            if access == UC_MEM_READ:
                write(address, 4, (word >> bit) & 1)
            else:
                write(register, 4, (word & ~(1 << bit)) | ((value & 1) << bit))
        if access == UC_MEM_READ:
            events.append(('read', address, width, read(address, width)))
        else:
            if address in (dma_status + 8, dma_status + 12):
                status = address - 8
                write(status, 4, read(status, 4) & ~value)
            events.append(('write', address, width, value))

    def read_ram_bit(uc, access, address, width, value, _):
        assert width == 4 and address % 4 == 0
        offset, bit = divmod((address - ram_alias) // 4, 8)
        write(address, 4, (read(TARGET.ram_base + offset, 1) >> bit) & 1)

    def instruction(uc, pc, width, _):
        nonlocal steps
        steps += 1

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, observe,
                 begin=0x40000000, end=0x42FFFFFF)
    ram_alias = 0x22000000
    alias_size = TARGET.ram_bytes * 32
    cpu.mem_map(ram_alias, alias_size)
    cpu.hook_add(UC_HOOK_MEM_READ, read_ram_bit, begin=ram_alias, end=ram_alias + alias_size - 1)
    cpu.hook_add(UC_HOOK_CODE, instruction)
    results = {}
    saved = [symbols[VAR_PREFIX + f'SVARW{i}'] for i in range(1, 5)]
    requested = [symbols[VAR_PREFIX + f'GVARW{i}'] for i in range(1, 5)]
    channels = [symbols[VAR_PREFIX + f'ARTIM3CH{i}'] for i in range(1, 5)]
    write(symbols[VAR_PREFIX + 'VARCW0'], 2, 32)
    write(symbols[VAR_PREFIX + 'VARCW1'], 2, 65)
    offsets = (0, 5, 4) if controller == 1 else (4, 5, 0)
    for stream, (vector, bit) in HANDLERS[controller].items():
        masks = [1 << (bit + offset) for offset in offsets]
        status = dma_status + 4 * (stream // 4)
        other = dma_status + 4 * (1 - stream // 4)
        unrelated = VALID_FLAGS & ~sum(masks)
        scenarios = [(flags, False) for flags in range(8)]
        if stream == 4:
            scenarios += [(4, True), (7, True)]
        for flags, channels_changed in scenarios:
            pending = unrelated | sum(mask for index, mask in enumerate(masks) if flags & (1 << index))
            write(status, 4, pending)
            write(other, 4, VALID_FLAGS)
            for index, (last, value, channel) in enumerate(zip(saved, requested, channels)):
                write(last, 2, 0)
                write(value, 2, (123, 2049, 2047, 42)[index] if channels_changed else 0)
                cpu.mem_write(channel, b'\x5a' * 150)
            expected = []
            for mask in masks:
                expected.append(('read', status, 4, pending))
                if pending & mask:
                    expected.append(('write', status + 8, 4, mask))
                    pending &= ~mask

            events.clear()
            steps = 0
            cpu.reg_write(UC_ARM_REG_LR, stop | 1)
            cpu.emu_start(symbols[f'APC_ISR_{vector}'] | 1, stop, count=20000)
            assert cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == stack
            dma_events = [event for event in events if dma_status <= event[1] < dma_status + 16]
            assert dma_events == expected, (stream, flags, dma_events, expected)
            assert read(status, 4) == unrelated and read(other, 4) == VALID_FLAGS
            results[(stream, flags, channels_changed)] = {
                'events': events.copy(),
                'channels': [bytes(cpu.mem_read(channel, 150)).hex() for channel in channels],
                'saved': [read(last, 2) for last in saved],
                'instructions': steps,
            }
    return results


def statistics(image, controller):
    report = json.loads((image.parent / 'build-statistics.json').read_bytes())
    assert report['sha256'] == sha(image)
    functions = {item['address']: item for item in report['functions']}
    symbols = full.symbols_at(image.with_suffix('.symbols.txt'))
    handlers = [functions[symbols[f'APC_ISR_{vector}']] for vector, _ in HANDLERS[controller].values()]
    helpers = {1: ('MIKRODMA1FLAGSF401_$$_APCDMA1',),
               2: ('APCSERIALBITS_$$_APCREADSERIALBIT', 'APCSERIALBITS_$$_APCWRITESERIALBIT')}
    targets = [functions.get(call['target'], {}).get('name', '')
               for routine in handlers for call in routine['calls']]
    flag_calls = sum(target.startswith(helpers[controller]) for target in targets)
    return {'binSha256': report['sha256'], 'flashBytes': report['memory']['flashUsed'],
            'disasmSha256': sha(image.with_suffix('.disasm.txt')), 'flagCallSites': flag_calls,
            'handlerInstructionBytes': sum(routine['instructionBytes'] for routine in handlers)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('candidate', type=Path)
    parser.add_argument('report', type=Path)
    parser.add_argument('--dma', choices=(1, 2), type=int, default=1)
    args = parser.parse_args()
    profiles = []
    for profile in ('debug', 'release'):
        before, after = (root / profile / 'MyProject.bin' for root in (args.baseline, args.candidate))
        old, new = exercise(before, args.dma), exercise(after, args.dma)
        assert old.keys() == new.keys()
        scenarios = []
        for (stream, flags, changed), expected in old.items():
            observed = new[(stream, flags, changed)]
            for key in ('events', 'channels', 'saved'):
                assert observed[key] == expected[key], (profile, stream, flags, changed, key)
            assert observed['instructions'] < expected['instructions'], (profile, stream, flags, changed)
            scenarios.append({'stream': stream, 'pending': flags, 'changedChannels': changed,
                              'before': expected['instructions'], 'after': observed['instructions']})
        old_stats, new_stats = statistics(before, args.dma), statistics(after, args.dma)
        assert old_stats['flagCallSites'] == 6 * len(HANDLERS[args.dma]) and new_stats['flagCallSites'] == 0
        profiles.append({'profile': profile, 'before': old_stats, 'after': new_stats, 'scenarios': scenarios})
    args.report.write_text(json.dumps({'status': 'passed', 'hardwareAccessed': False,
                                       'profiles': profiles}, indent=2) + '\n', encoding='utf-8')
    for row in profiles:
        gains = [case['before'] - case['after'] for case in row['scenarios']]
        print(row['profile'], len(gains), min(gains), max(gains), row['after'])


if __name__ == '__main__':
    main()
