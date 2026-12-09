"""Run a neutral UART5 RX DMA setup probe in the two F767 build profiles."""

import json
import struct

import apc
from compat import armbuild
from compat.frontend import translate
from compat.rtl import ensure_compact_rtl
from compat.targets import get_target
from run_f767_goz_uart import build_machine, load, read_symbols, store
from test_f767_uart5_rx_dma import UNIT
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_SP


NAME = 'AeroUART5RxProbe'
WORK = apc.ROOT / 'build/aero15t-uart5-rx'
LAYOUT = 'aero15t'
BUFFER, SIZE, COUNT = 0x2000ADE5, 130, 128
CONTROL, NDTR, M0AR = 0x40026010, 0x40026014, 0x4002601C
SEED = 0x02404040
MARKER = 0x600D0075
PROGRAM = '''program AeroUART5RxProbe;
{$mode objfpc}{$H-}
uses uUART5DMA;
var Results: array[0..1] of DWord;
begin
  UART5StrBuf := 19;
  UART5EndBuf := 57;
  UART5DMAinit;
  Results[0] := UART5StrBuf or (UART5EndBuf shl 8);
  Results[1] := $600D0075;
  while true do;
end.
'''


def verify(out, flash_bytes):
    image = (out / f'{NAME}.bin').read_bytes()
    symbols = read_symbols(out / f'{NAME}.symbols.txt')
    result, first, last = (
        next(value for label, value in symbols.items() if label.endswith('_$$_' + name))
        for name in ('RESULTS', 'UART5STRBUF', 'UART5ENDBUF')
    )
    cpu = build_machine(image)
    sp, reset = struct.unpack_from('<II', image)
    cpu.reg_write(UC_ARM_REG_SP, sp)
    cpu.mem_write(BUFFER - 1, bytes([0xA5]) * (SIZE + 2))
    store(cpu, CONTROL, SEED)
    trace, clears, completed = [], [], []

    def observe(core, access, address, width, value, _data):
        if access == UC_MEM_READ:
            if address == CONTROL:
                trace.append(('read', address, width, load(core, address)))
            return
        if address == result + 4 and value == MARKER:
            completed.append(True)
            core.emu_stop()
        if BUFFER - 1 <= address <= BUFFER + SIZE:
            clears.append((address, width, value))
        if address in (CONTROL, M0AR, NDTR, first, last):
            trace.append(('write', address, width, value))

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, observe)
    cpu.emu_start(reset, 0, count=20000)
    expected = [
        ('write', first, 1, 19), ('write', last, 1, 57),
        ('read', CONTROL, 4, SEED), ('write', CONTROL, 4, SEED | 0x100),
        ('write', M0AR, 4, BUFFER), ('write', NDTR, 4, COUNT),
        ('write', first, 1, 0), ('write', last, 1, 0),
        ('read', CONTROL, 4, SEED | 0x100), ('write', CONTROL, 4, SEED | 0x101),
    ]
    assert completed and load(cpu, result) == 0, trace
    active_trace = next(index for index, event in enumerate(trace) if event[1] == CONTROL) - 2
    assert trace[active_trace:] == expected, trace
    assert clears == [(address, 1, 0) for address in range(BUFFER, BUFFER + SIZE)], clears
    assert cpu.mem_read(BUFFER - 1, SIZE + 2) == bytes([0xA5]) + bytes(SIZE) + bytes([0xA5])
    return {'flashBytes': flash_bytes, 'startupByteWrites': len(clears), 'orderedAccesses': expected}


def main():
    root = apc.ROOT
    target = get_target('STM32F767ZI')
    backend = apc.backend()
    inputs = WORK / 'inputs'
    inputs.mkdir(parents=True, exist_ok=True)
    entry = inputs / f'{NAME}.pp'
    unit, metadata = translate(UNIT, target=target.name, goz_window_uart5_rx=True,
                               uart2_rx_dtcm_layout=LAYOUT)
    assert metadata['fixedUART5RxDMABuffer']
    for path, text in ((entry, PROGRAM), (inputs / 'uUART5DMA.pas', unit)):
        path.write_text(text, encoding='ascii', newline='\r\n')

    rtl = ensure_compact_rtl(backend, target.arch)
    checks = {}
    for profile in ('Debug', 'Release'):
        out = WORK / profile.lower()
        config = {
            'root': root, 'name': NAME, 'source': entry, 'output': out,
            'compiler': root / 'fpc-arm/source/compiler/ppcrossarm.exe',
            'rtl': rtl, 'board': root / 'fpc-arm/board',
            'unitPaths': [inputs, root / 'compat/runtime'], 'target': target.name,
            'fixedDTCMRecord': True, 'dtcmLayout': LAYOUT, 'fixedUART5RxDMABuffer': True,
        }
        with backend.project_lock(out):
            build = armbuild.build(config, profile.lower(), backend)
        assert build['fixedUART5RxDMABuffer'] == {'address': BUFFER, 'bytes': SIZE, 'transferBytes': COUNT}
        checks[profile] = verify(out, build['flashBytes'])

    result = {'target': target.name, 'hardwareTested': False, 'profiles': checks}
    (WORK / 'results.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(f'PASS: {target.name} UART5 RX DMA setup and startup byte writes in both profiles')


if __name__ == '__main__':
    main()
