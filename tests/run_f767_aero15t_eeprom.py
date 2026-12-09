"""Check the I2C2 DMA EEPROM transfer setup in generated Cortex-M7 code."""

import json

from unicorn import UC_HOOK_MEM_WRITE

import apc
from audit_aero15t_frontend import SNAPSHOT
from compat.goz_f767_eeprom_regs import FIX
from run_f767_goz_uart import build_machine, read_symbols, store
from run_f767_i2c2_runtime import call
from run_f767_goz_window_legacy_math import write


WORK = apc.ROOT / 'build/f767-aero15t-eeprom'
NAME = 'EepromDmaProbe'
LIBRARIES = ('gpio-f767', 'nvic-f767', 'bit-ops-f767', 'i2c2-f767', 'eeprom-registers-f767', 'delay-f767')
FIXES = (FIX, 'aero15t-strtofloat', 'aero15t-vector-real', 'aero15t-atan2', 'aero15t-position-char')
PROGRAM = """program EepromDmaProbe;
uses uEEPROM;
var Buffer: array [0..31] of Byte;
begin
  EEWriteMem($1234,@Buffer[0],3);
  EEReadMem($1234,@Buffer[0],3);
  while True do;
end.
"""
CR2 = 0x40005804
TX_CR, TX_NDTR, TX_M0AR = 0x40026070, 0x40026074, 0x4002607C
RX_CR, RX_NDTR, RX_M0AR = 0x40026058, 0x4002605C, 0x40026064
BUFFER = 0x20070000


def check(image, symbols):
    cpu = build_machine(image, symbols)
    payload = bytes.fromhex('a579c3')
    cpu.mem_write(BUFFER, payload)
    events = []
    observed_tx = []
    tx_address = None

    def trace(machine, _kind, address, width, value, _data):
        nonlocal tx_address
        assert width == 4, (hex(address), width)
        events.append((address, value))
        if address == TX_M0AR:
            tx_address = value
        elif address == CR2:
            stream = RX_CR if value & 0x400 else TX_CR
            if stream == TX_CR:
                count = (value >> 16) & 255
                observed_tx.append(bytes(machine.mem_read(tx_address, count)).hex())
            store(machine, stream, 0)

    cpu.hook_add(UC_HOOK_MEM_WRITE, trace, begin=0x40000000, end=0x4002FFFF)
    entries = {name: next(value for symbol,value in symbols.items()
                         if symbol.startswith(f'UEEPROM_$$_{name}$'))
               for name in ('EEWRITEMEM', 'EEREADMEM')}

    call(cpu, entries['EEWRITEMEM'], 0x1234, BUFFER, 3)
    assert observed_tx == ['1234a579c3'], observed_tx
    write_value = 0x020520A0
    assert events == [(TX_CR, 0), (TX_M0AR, tx_address), (TX_NDTR, 5),
                      (TX_CR, 1), (CR2, write_value)], events

    events.clear()
    call(cpu, entries['EEREADMEM'], 0x1234, BUFFER, 3)
    assert observed_tx == ['1234a579c3', '1234'], observed_tx
    assert events == [(TX_CR, 0), (TX_M0AR, tx_address), (TX_NDTR, 2), (TX_CR, 1),
                      (CR2, 0x000220A0), (RX_CR, 0), (RX_CR, 0), (RX_M0AR, BUFFER),
                      (RX_NDTR, 3), (RX_CR, 1), (CR2, 0x020324A0)], events
    return {'transmitData': observed_tx, 'writeControl': write_value, 'readTrace': events}


def main():
    source = write(WORK / (NAME + '.mpas'), PROGRAM)
    # The archived uEEPROM imports uPerf but uses none of its declarations.
    interface = write(WORK / 'uPerf.mpas', 'unit uPerf; interface implementation end.\n')
    units = [SNAPSHOT/'VarConst/uEEPROM.mpas', SNAPSHOT/'Libs/uLibProc.mpas', interface]
    report = {}
    for profile in ('debug', 'release'):
        out = WORK / profile
        built = apc.build(source, units, out, profile, target='STM32F767ZI', fixes=FIXES, libraries=LIBRARIES)
        symbols = read_symbols(out / (NAME+'.symbols.txt'))
        report[profile] = check((out / (NAME+'.bin')).read_bytes(), symbols)
        report[profile]['sha256'] = built['sha256']
        print(profile, '5 write and 11 read MMIO stores', flush=True)
    (WORK/'machine.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
