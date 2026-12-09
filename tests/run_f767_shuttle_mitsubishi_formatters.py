"""Verify Shuttle Mitsubishi's LongWord decimal and Word hex output."""
import argparse
import json
from hashlib import sha256
from random import Random

import apc
from compat.corpus import sha, verify_snapshot
from run_f767_goz_uart import SP, build_machine, read_symbols
from run_f767_shuttle_mitsubishi_conversions import BUFFER, CARDINALITY, SRAM_END, invoke, monitor
from run_f767_shuttle_pwm import EXPECTED, HALT, LISTING, REFERENCE, SNAPSHOT, TARGET
from run_goz_shuttle_dtcm_profile import write_fixture
from unicorn.arm_const import UC_ARM_REG_SP


WORK = apc.ROOT / 'build/f767-shuttle-mitsubishi-formatters'
NAME = 'MitsubishiFormattersProbe'
NATIVE_DECIMAL = 0x08004FCC
NATIVE_HEX = 0x08003E18
MAX_LONGWORD = (1 << 32)-1
POWER_BOUNDARIES = [2**power for power in range(1, 33)] + [10**power for power in range(1, 10)]
SAMPLES = sorted(set(range(256)) | set(Random(3039).sample(range(MAX_LONGWORD+1), 10000)) |
                 {boundary+delta for boundary in POWER_BOUNDARIES for delta in range(-2, 3)
                  if 0 <= boundary+delta <= MAX_LONGWORD})


def fixture():
    path = WORK / 'fixtures' / f'{NAME}.mpas'
    path.parent.mkdir(parents=True, exist_ok=True)
    write_fixture(path, f'''program {NAME};
var TempStr: String[25];
    Digits: String[4];
    Clc: DWord;
    Dist: Word;
begin
  LongWordToStr(Clc,TempStr);
  WordToHex(Dist,Digits);
  while true do;
end.
''')
    return path


def exercise(image, decimal, hex_word):
    cpu = build_machine(image)
    outcomes = {}
    for key, entry, values, pattern, width in (
        ('decimal', decimal, SAMPLES, '{:10d}', 11),
        ('hex', hex_word, range(CARDINALITY), '{:04X}', 5),
    ):
        digest = sha256()
        for value in values:
            cpu.mem_write(BUFFER-1, b'\xA5'*(width+2))
            invoke(cpu, entry, value, BUFFER, width-1, instruction_limit=500)
            output = bytes(cpu.mem_read(BUFFER-1, width+2))
            assert output == b'\xA5' + pattern.format(value).encode('ascii') + b'\0\xA5', (value, output)
            digest.update(output[1:-1])
        outcomes[key] = {'cases': len(values), 'digest': digest.hexdigest()}
    return outcomes


def check_accesses(image, decimal, hex_word, halt=None):
    cpu = build_machine(image)
    scratch = SRAM_END-11
    trace = monitor(cpu, scratch, SRAM_END-1)
    outcomes = {}
    for name, entry, cases, width in (
        ('decimal', decimal, (0, 9, 10, 123, 1000000000, 2147483648, MAX_LONGWORD), 11),
        ('hex', hex_word, (0, 9, 10, 15, 16, 0xFE12, 0xFFFF), 5),
    ):
        outcomes[name] = {}
        for value in cases:
            trace.clear()
            invoke(cpu, entry, value, scratch, width-1, instruction_limit=500)
            assert all(op=='write' and 0<=offset<width and size==1 for op,offset,size,_ in trace)
            outcomes[name][value] = trace.copy()
        if halt is not None:
            trace.clear()
            assert invoke(cpu, entry, cases[-1], scratch, width-2, stop=halt) == 201 and not trace
            cpu.reg_write(UC_ARM_REG_SP, SP)
    return outcomes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--native-only', action='store_true')
    modes.add_argument('--reuse', action='store_true')
    options = parser.parse_args()
    snapshot = verify_snapshot(SNAPSHOT)
    assert sha(REFERENCE) == EXPECTED['bin'] and sha(LISTING) == EXPECTED['lst']
    image = REFERENCE.read_bytes()
    expected = exercise(image, NATIVE_DECIMAL, NATIVE_HEX)
    native_traces = check_accesses(image, NATIVE_DECIMAL, NATIVE_HEX)
    report = {'archiveSha256': EXPECTED['bin'], 'listingSha256': EXPECTED['lst'],
              'native': {'outputs': expected, 'traces': native_traces}, 'profiles': {}}
    print('mPARM', *(f'{t["cases"]} {name}' for name,t in expected.items()), flush=True)
    if not options.native_only:
        for profile in ('debug', 'release'):
            out = WORK / profile
            binary = out / f'{NAME}.bin'
            if not options.reuse:
                built = apc.build(fixture(), [], out, profile, target=TARGET.name)
                assert built['sha256'] == sha(binary)
            symbols = read_symbols(out / f'{NAME}.symbols.txt')
            decimal, = (value for name,value in symbols.items() if '_$$_MIKROLONGWORDTOSTR$' in name)
            hex_word, = (value for name,value in symbols.items() if '_$$_MIKROWORDTOHEX$' in name)
            image = binary.read_bytes()
            observed = exercise(image, decimal, hex_word)
            assert observed == expected
            traces = check_accesses(image, decimal, hex_word, halt=symbols[HALT])
            assert traces == native_traces
            report['profiles'][profile] = {'outputs': observed, 'traces': traces, 'shortBufferErrors': [201,201],
                                           'flashBytes': len(image), 'sha256': sha(binary)}
            print(profile, *(f'{t["cases"]} {name}' for name,t in observed.items()), '2 short buffers', flush=True)
    assert snapshot == verify_snapshot(SNAPSHOT) and sha(REFERENCE) == EXPECTED['bin'] and sha(LISTING) == EXPECTED['lst']
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / 'results.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
