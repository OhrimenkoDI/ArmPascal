"""Compare actual linked GOZ-Shuttle MainCycle routines on Cortex-M7 in Unicorn."""

import argparse
from collections import deque
from dataclasses import dataclass
import hashlib
from itertools import product
import json
from pathlib import Path

from run_f767_goz_uart import FLASH, SP, read_symbols, store
from run_f767_shuttle_mitsubishi_boardless import EXIT, MAINVAR, machine
from unicorn import (UC_HOOK_CODE, UC_HOOK_MEM_INVALID, UC_HOOK_MEM_READ,
                     UC_HOOK_MEM_WRITE, UC_MEM_READ)
from unicorn.arm_const import (UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC, UC_ARM_REG_FPSCR,
                               UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_SP, UC_ARM_REG_XPSR)


ENTRY = 'UMAINCYCLE_$$_MAINCYCLE'
DTCM_BYTES = 1060
PAGE = 4096
TIMER_BASES = (0x40000000, 0x40000400, 0x40000C00)
FIXED_INPUTS = {'MainStatus': 0x2000F000, 'InpProg': 0x2000F008, 'OutPhys': 0x2000F014}
RAM_VALUES = {
    'Timer20msSet': ('U_$UTIMING_$$_TIMER20MSSET', 1),
    'Timer1SecFor': ('U_$UTIMERS_$$_TIMER1SECFOR', 1),
    'LifeBitCounter': ('U_$UMAINCYCLE_$$_LIFEBITCNT', 1),
    'TimerDCDrive': ('U_$UPERF_$$_TIMERDCDRIVE', 2),
    'TimerBeep': ('U_$UPERF_$$_TIMERBEEP', 2),
    'TimerBeepError': ('U_$UPERF_$$_TIMERBEEPERROR', 2),
    'TimerRC': ('U_$UTIMERS_$$_TIMERRC', 2),
    'TimerLastCycle': ('U_$UMITSUBISHI_$$_TIMERLASTCYCLE', 4),
    'AllBits': ('U_$UPERF_$$_ALLBITS', 4),
    'AllFlags': ('U_$UMAINCYCLE_$$_ALLFLAGS', 4),
}
CAMERA = 'UNAVICAM_$$_TESTCONNECTCAM'
CALL_ARGUMENTS = {
    'UPOWERGRAPHUDP_$$_PGADDDATA$BYTE$SMALLINT': (0xFF, 0xFFFF),
    'UMESSAGE_$$_MSGADD$WORD': (0xFFFF,),
    'UPERF_$$_SETCOLORLIGHT$BYTE': (0xFF,),
}


@dataclass
class Firmware:
    result: dict
    image: bytes
    symbols: dict
    sections: list
    functions: dict


def load_firmware(result_path):
    result = json.loads(result_path.read_bytes())
    if (result['status'], result['profile'], result['target'], result['dtcmLayout']) != (
        'passed', 'release', 'STM32F767ZI', 'goz-shuttle',
    ) or result['fixedDTCMRecord'] != {'address': MAINVAR, 'bytes': DTCM_BYTES}:
        raise ValueError(f'Expected a complete GOZ-Shuttle Release in {result_path}')
    if len(result['legacyProject']['sources']) != 29 or result['legacyProject']['excludedUnits']:
        raise ValueError(f'Expected all 29 GOZ-Shuttle modules in {result_path}')

    output = result_path.parent
    image = (output / 'G3D.bin').read_bytes()
    if (len(image), hashlib.sha256(image).hexdigest()) != (result['flashBytes'], result['sha256']):
        raise ValueError(f'G3D.bin does not match {result_path}')
    stats = json.loads((output / result['statistics']['json']).read_bytes())
    symbols = read_symbols(output / 'G3D.symbols.txt')
    functions = {row['address']: row['name'] for row in stats['functions']}
    if functions.get(symbols[ENTRY]) != ENTRY:
        raise ValueError(f'MainCycle symbol and build statistics disagree in {output}')
    return Firmware(result, image, symbols, stats['sections'], functions)


def load_initialized_ram(cpu, firmware):
    for section in firmware.sections:
        if not section['loaded'] or section['address'] == section['loadAddress']:
            continue
        offset = section['loadAddress'] - FLASH
        size = section['bytes']
        assert 0 <= offset <= len(firmware.image) - size, section
        cpu.mem_write(section['address'], firmware.image[offset:offset + size])


def run_cycle(firmware, inputs):
    cpu = machine(firmware.image)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    cpu.reg_write(UC_ARM_REG_C1_C0_2, 0x00F00000)
    cpu.reg_write(UC_ARM_REG_FPEXC, 1 << 30)
    cpu.reg_write(UC_ARM_REG_FPSCR, firmware.result['startupFPSCRSetBits'])
    cpu.reg_write(UC_ARM_REG_SP, SP)
    cpu.reg_write(UC_ARM_REG_LR, EXIT | 1)
    load_initialized_ram(cpu, firmware)
    ram = {name: (firmware.symbols[symbol], width) for name, (symbol, width) in RAM_VALUES.items()}
    for name, value in inputs.items():
        address, width = ram[name] if name in ram else (FIXED_INPUTS[name], 4)
        cpu.mem_write(address, value.to_bytes(width, 'little'))

    mapped = set()

    def map_peripheral(address):
        page = address & ~(PAGE - 1)
        if page not in mapped:
            cpu.mem_map(page, PAGE)
            mapped.add(page)

    for index, base in enumerate(TIMER_BASES):
        map_peripheral(base)
        store(cpu, base + 0x24, 0x222020 + index * 0x310)
        store(cpu, base + 0x2C, 0x332008 + index * 0x250)

    mmio, calls, recent = [], [], deque(maxlen=17)
    entries = set()
    instructions = camera_calls = 0

    def observe(uc, access, address, width, value, _user):
        if not (0x40000000 <= address < 0x60000000 or 0xE000E100 <= address < 0xE000E500):
            return
        read = access == UC_MEM_READ
        if read:
            value = int.from_bytes(uc.mem_read(address, width), 'little')
        mmio.append(('read' if read else 'write', f'{address:08X}', width, value))

    def invalid(_uc, _access, address, width, _value, _user):
        if not 0x40000000 <= address <= 0x60000000 - width:
            return False
        map_peripheral(address)
        map_peripheral(address + width - 1)
        return True

    def observe_instruction(uc, address, _size, _user):
        nonlocal instructions, camera_calls
        instructions += 1
        name = firmware.functions.get(address)
        if name is None:
            return
        entries.add(name)
        recent.append(name)
        if name in CALL_ARGUMENTS:
            registers = (UC_ARM_REG_R0, UC_ARM_REG_R1)
            arguments = tuple(uc.reg_read(reg) & mask for reg, mask in zip(registers, CALL_ARGUMENTS[name]))
            calls.append((name, arguments))
        if name == CAMERA:
            # Leave the fresh camera and Ethernet state disconnected.
            camera_calls += 1
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, observe)
    cpu.hook_add(UC_HOOK_MEM_INVALID, invalid)
    cpu.hook_add(UC_HOOK_CODE, observe_instruction)
    try:
        cpu.emu_start(firmware.symbols[ENTRY] | 1, EXIT, count=300_000)
    except Exception as error:
        raise RuntimeError(f'MainCycle stopped at {cpu.reg_read(UC_ARM_REG_PC):08X} for {inputs}, '
                           f'last entries {list(recent)}') from error
    assert (cpu.reg_read(UC_ARM_REG_PC), cpu.reg_read(UC_ARM_REG_SP)) == (EXIT, SP), (
        inputs, cpu.reg_read(UC_ARM_REG_PC), cpu.reg_read(UC_ARM_REG_SP), list(recent),
    )
    observable = {
        'mmio': mmio,
        'calls': calls,
        'cameraCalls': camera_calls,
        'dtcm': bytes(cpu.mem_read(MAINVAR, DTCM_BYTES)),
        'ram': {name: int.from_bytes(cpu.mem_read(address, width), 'little')
                for name, (address, width) in ram.items()},
        'fpscr': cpu.reg_read(UC_ARM_REG_FPSCR),
    }
    return observable, instructions, entries


def compare(reference, candidate):
    timer_presets = {'TimerRC': 5, 'TimerDCDrive': 7, 'TimerBeep': 35, 'TimerBeepError': 4}
    scenarios = product((0, 1), (0, 49), (0, 1 << 15), (0, 1 << 17), (0, 1 << 15))
    fields = ('Timer20msSet', 'LifeBitCounter', 'InpProg', 'MainStatus', 'OutPhys')
    report = {
        'referenceSha256': reference.result['sha256'],
        'candidateSha256': candidate.result['sha256'],
        'referenceFlashBytes': reference.result['flashBytes'],
        'candidateFlashBytes': candidate.result['flashBytes'],
        'cases': 0,
        'dtcmBytesPerCase': DTCM_BYTES,
        'referenceInstructions': 0,
        'candidateInstructions': 0,
        'mmioTransactions': 0,
        'observedCalls': 0,
        'modeledCameraCalls': 0,
    }
    functions = set()
    for scenario in scenarios:
        inputs = {**timer_presets, **dict(zip(fields, scenario, strict=True))}
        expected, expected_count, _ = run_cycle(reference, inputs)
        actual, actual_count, entries = run_cycle(candidate, inputs)
        for part, value in expected.items():
            if actual[part] != value:
                raise AssertionError(f'{part} differs for {inputs}\n'
                                     f'OFF: {value!r}\nNOCSE: {actual[part]!r}')
        report['cases'] += 1
        report['referenceInstructions'] += expected_count
        report['candidateInstructions'] += actual_count
        report['mmioTransactions'] += len(actual['mmio'])
        report['observedCalls'] += len(actual['calls'])
        report['modeledCameraCalls'] += actual['cameraCalls']
        functions.update(entries)
    report['candidateFunctionsReached'] = len(functions)
    assert report['mmioTransactions'] and report['observedCalls'] and report['modeledCameraCalls'], report
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference', required=True, type=Path, help='Build-result JSON with local optimization OFF')
    parser.add_argument('--candidate', required=True, type=Path, help='Build-result JSON with local NOCSE')
    args = parser.parse_args()
    reference, candidate = load_firmware(args.reference), load_firmware(args.candidate)
    if reference.result['sha256'] == candidate.result['sha256']:
        parser.error('reference and candidate use the same firmware image')
    print(json.dumps(compare(reference, candidate), indent=2))


if __name__ == '__main__':
    main()
