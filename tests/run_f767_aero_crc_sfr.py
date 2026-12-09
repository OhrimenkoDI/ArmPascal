"""Verify order and widths of F767 CRC register accesses in ARM images."""

import hashlib
import json
import struct
from unittest.mock import patch

import apc
from compat.goz_window_device_sfr import AERO_CRC_FIX, TARGET
from run_f767_goz_uart import build_machine, load, read_symbols, store
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_SP


WORK = apc.ROOT / 'build/f767-aero-crc-sfr'
NAME = 'AeroCRCProbe'
CLOCK, CRC_DR, CRC_CR, CRC_INIT, CRC_POL = 0x40023830, 0x40023000, 0x40023008, 0x40023010, 0x40023014
MARKER = 0x600D00C7
SAMPLE_READ = 0x76543210
CLOCK_SEED = 0x00000201
UNIT = '''unit uEtherFun;
var Results: array[0..1] of DWord;
procedure Exercise;
implementation
procedure Exercise;
var addr8: ^Byte;
    addr32: ^DWord;
begin
  RCC_AHB1ENR.CRCEN := 1;
  CRC_POL := $04C11DB7;
  CRC_INIT := $FFFFFFFF;
  CRC_CR := 0;
  CRC_CR.B7 := 1;
  CRC_CR.B0 := 1;
  CRC_CR.B6 := 0;
  CRC_CR.B5 := 1;
  addr8 := @CRC_DR;
  addr8^ := $11;
  addr8^ := $11;
  CRC_CR.B6 := 1;
  CRC_CR.B5 := 1;
  addr32 := @CRC_DR;
  addr32^ := $ABCD0123;
  addr32^ := $ABCD0123;
  CRC_CR.B6 := 0;
  CRC_CR.B5 := 1;
  addr8^ := $FF;
  Results[0] := CRC_DR xor $FFFFFFFF;
  Results[1] := $600D00C7;
end;
end.
'''
PROGRAM = '''program AeroCRCProbe;
uses uEtherFun;
begin
  Exercise;
  while true do;
end.
'''


def verify(out, image):
    symbols = read_symbols(out / f'{NAME}.symbols.txt')
    result, = (value for label, value in symbols.items() if label.endswith('_$$_RESULTS'))
    cpu = build_machine(image)
    sp, reset = struct.unpack_from('<II', image)
    cpu.reg_write(UC_ARM_REG_SP, sp)
    store(cpu, CLOCK, CLOCK_SEED)
    trace, complete = [], []

    def observe(core, access, address, width, value, _data):
        if access == UC_MEM_READ:
            if address == CRC_CR:
                store(core, CRC_CR, load(core, CRC_CR) & ~1)
            if address == CRC_DR:
                store(core, CRC_DR, SAMPLE_READ)
            if address in (CLOCK, CRC_DR, CRC_CR):
                trace.append(('read', address, width, load(core, address)))
        elif address in (CLOCK, CRC_DR, CRC_CR, CRC_INIT, CRC_POL):
            trace.append(('write', address, width, value))
        elif address == result + 4 and value == MARKER:
            complete.append(True)
            core.emu_stop()

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, observe)
    cpu.emu_start(reset, 0, count=20000)
    assert complete and load(cpu, result) == (SAMPLE_READ ^ 0xFFFFFFFF)
    expected = [
        ('read', CLOCK, 4, CLOCK_SEED), ('write', CLOCK, 4, CLOCK_SEED | 0x1000),
        ('write', CRC_POL, 4, 0x04C11DB7), ('write', CRC_INIT, 4, 0xFFFFFFFF),
        ('write', CRC_CR, 4, 0),
        ('read', CRC_CR, 4, 0), ('write', CRC_CR, 4, 0x80),
        ('read', CRC_CR, 4, 0x80), ('write', CRC_CR, 4, 0x81),
        ('read', CRC_CR, 4, 0x80), ('write', CRC_CR, 4, 0x80),
        ('read', CRC_CR, 4, 0x80), ('write', CRC_CR, 4, 0xA0),
        ('write', CRC_DR, 1, 0x11), ('write', CRC_DR, 1, 0x11),
        ('read', CRC_CR, 4, 0xA0), ('write', CRC_CR, 4, 0xE0),
        ('read', CRC_CR, 4, 0xE0), ('write', CRC_CR, 4, 0xE0),
        ('write', CRC_DR, 4, 0xABCD0123), ('write', CRC_DR, 4, 0xABCD0123),
        ('read', CRC_CR, 4, 0xE0), ('write', CRC_CR, 4, 0xA0),
        ('read', CRC_CR, 4, 0xA0), ('write', CRC_CR, 4, 0xA0),
        ('write', CRC_DR, 1, 0xFF), ('read', CRC_DR, 4, SAMPLE_READ),
    ]
    assert trace == expected, trace
    return trace


def main():
    directory = WORK / 'inputs'
    directory.mkdir(parents=True, exist_ok=True)
    source, unit = directory / f'{NAME}.mpas', directory / 'uEtherFun.mpas'
    for path, body in ((source, PROGRAM), (unit, UNIT)):
        path.write_bytes(body.replace('\n', '\r\n').encode('ascii'))
    fixture_sha = hashlib.sha256(unit.read_bytes()).hexdigest()
    profiles = {}
    for profile in ('debug', 'release'):
        out = WORK / profile
        with patch('compat.goz_window_device_sfr.AERO_CRC_SHA', fixture_sha):
            built = apc.build(source, [unit], out, profile, target=TARGET, fixes=(AERO_CRC_FIX,))
        trace = verify(out, (out / f'{NAME}.bin').read_bytes())
        profiles[profile] = {'flashBytes':built['flashBytes'], 'trace':trace}
    report = {'target':TARGET, 'hardwareTested':False, 'profiles':profiles}
    (WORK / 'trace.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(f'{TARGET} CRC MMIO, 27 exact accesses passed in Debug and Release')


if __name__ == '__main__':
    main()
