"""Compare the F767 SPI3 DMA address stores and check W1C semantics."""

import json
import struct
from unittest.mock import patch

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ

import apc
from audit_aero15t_dtcm_startup import LISTING, LISTING_SHA
from compat.f767_spi_dma import CR, LIFCR, LISR, M0AR, NDTR, PAR, REGISTERS, ROLE, SPI3_DR, TARGET
from compat.frontend import CompatibilityError, translate
from run_dma_config import write
from run_f767_goz_uart import build_machine, read_symbols, store
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/f767-spi-dma'
NAME, MARKER = 'SpiDmaProbe', 0x600D0074
DTCM = 0x20000000
ENTRY = 0x0800EDDC
STOP = 0x0800EDEE
LITERALS = (0x0800EF50,0x0800EF54,0x0800EF58,0x0800EF5C,0x0800EF60)
ARCHIVED_BUFFER = 0x2000AFCC
COUNT = 136
PROGRAM = '''program SpiDmaProbe;
uses SpiProbeUnit;
var Results: array[0..1] of DWord;
begin
  Configure;
  Rearm;
  Results[0] := BufferBytes;
  Results[1] := $600D0074;
  while true do;
end.
'''
UNIT = '''unit SpiProbeUnit;
procedure Configure;
procedure Rearm;
function BufferBytes:DWord;
const Count=136;
implementation
var BytesFromSpi: array[Count+10] of Char;
function BufferBytes:DWord;
begin result:=SizeOf(BytesFromSpi); end;
procedure Configure;
begin
  DMA1_S2CR := 0;
  while (DMA1_S2CR.EN=1) do nop;
  CTCIF2_DMA1_LIFCR_bit := 1;
  CHTIF2_DMA1_LIFCR_bit := 1;
  CTEIF2_DMA1_LIFCR_bit := 1;
  CDMEIF2_DMA1_LIFCR_bit := 1;
  DMA1_S2PAR := @SPI3_DR;
  DMA1_S2M0AR := @BytesFromSpi[0];
  DMA1_S2NDTR := Count;
  DMA1_S2CR.MINC := 1;
  DMA1_S2CR.TCIE := 1;
  EN_DMA1_S2CR_bit := 1;
end;
procedure Rearm;
begin
  EN_DMA1_S2CR_bit := 0;
  if TCIF2_DMA1_LISR_bit then CTCIF2_DMA1_LIFCR_bit := 1;
  DMA1_S2NDTR := Count;
  EN_DMA1_S2CR_bit := 1;
end;
end.
'''


def native_trace():
    image = native({'setup':(ENTRY,STOP,LITERALS)},listing=LISTING,checksum=LISTING_SHA)
    machine = build_machine(image)
    writes = []
    machine.hook_add(UC_HOOK_MEM_WRITE,lambda _m,_op,address,width,value,_c:
                     writes.append((address,width,value)))
    machine.emu_start(ENTRY|1,STOP,count=30)
    assert writes == [(REGISTERS[PAR],4,SPI3_DR), (REGISTERS[M0AR],4,ARCHIVED_BUFFER),
                      (REGISTERS[NDTR],4,COUNT)], writes
    return writes


def machine_trace(out):
    image = (out/(NAME+'.bin')).read_bytes()
    symbols = read_symbols(out/(NAME+'.symbols.txt'))
    assert symbols['U_$SPIPROBEUNIT_$$_BYTESFROMSPI'] == DTCM
    results, = (value for name,value in symbols.items() if name.endswith('_$$_RESULTS'))
    machine = build_machine(image)
    store(machine,REGISTERS[LISR],1<<21)
    store(machine,REGISTERS[LIFCR],0xFFFFFFFF)
    events = []
    addresses = set(REGISTERS.values())

    def observe(cpu,operation,address,width,value,_context):
        written = None if operation == UC_MEM_READ else value
        if address in addresses:
            events.append((address,width,written))
        if address == results+4 and written == MARKER:
            cpu.emu_stop()

    machine.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,observe)
    _, reset = struct.unpack_from('<II',image)
    machine.emu_start(reset,0,count=500000)
    assert struct.unpack('<II',machine.mem_read(results,8)) == (147,MARKER)
    return events


def main():
    directory = WORK/'inputs'
    directory.mkdir(parents=True,exist_ok=True)
    source = write(directory/(NAME+'.mpas'),PROGRAM)
    unit = write(directory/'SpiProbeUnit.mpas',UNIT)
    expected = native_trace()
    report = {'nativeWrites':expected}
    for profile in ('debug','release'):
        out = WORK/profile
        with patch('compat.goz_window_device_sfr.roles_for_target',return_value={str(unit):ROLE}):
            built = apc.build(source,[unit],out,profile,target=TARGET)
        assert built['additionalRam'] == [
            {'name':'DTCM RAM', 'address':DTCM, 'bytes':160, 'capacityBytes':0x20000},
        ]
        events = machine_trace(out)
        assert [event for event in events if event[0] in {REGISTERS[k] for k in (PAR,M0AR,NDTR)}] == [
            expected[0], (REGISTERS[M0AR],4,DTCM), expected[2], expected[2],
        ], events
        assert [event for event in events if event[0] == REGISTERS[LIFCR]] == [
            (REGISTERS[LIFCR],4,1<<bit) for bit in (21,20,19,18,21)
        ], events
        assert events[-2:] == [(REGISTERS[CR],4, None),(REGISTERS[CR],4,0x411)], events
        report[profile] = {'flashBytes':built['flashBytes'], 'sha256':built['sha256'], 'dmaAccesses':events}
        print(profile,'ordered DMA address stores, W1C commands and rearm passed')
    for invalid in (
        UNIT.replace('DMA1_S2NDTR := Count','DMA1_S2NDTR := 148'),
        UNIT.replace('BytesFromSpi[0]','BytesFromSpi[1]'),
        UNIT.replace('CTCIF2_DMA1_LIFCR_bit := 1','CTCIF2_DMA1_LIFCR_bit := 0'),
        UNIT.replace('DMA1_S2CR.MINC := 1','DMA1_S2CR.MSIZE0 := 1'),
    ):
        try:
            translate(invalid,target=TARGET,goz_window_device_sfr=ROLE)
        except CompatibilityError as error:
            assert error.code == 'MP046', error
        else:
            raise AssertionError('Accepted unverified DMA setup')
    (WORK/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
