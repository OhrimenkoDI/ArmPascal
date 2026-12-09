"""Check indexed F767 SYSCFG MMIO in Debug and Release machine code."""

import json
import struct

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ

import apc
from audit_aero15t_dtcm_startup import LISTING, LISTING_SHA
from compat.frontend import CompatibilityError, translate
from run_dma_config import write
from run_f767_goz_uart import build_machine, read_symbols, store
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/f767-absolute-sfr-array'
TARGET = 'STM32F767ZI'
NAME, MARKER = 'SfrArrayProbe', 0x600D0075
FIRST, LAST = 0x40013808, 0x40013814
ARCHIVED_START, ARCHIVED_END, ARCHIVED_LITERAL = 0x0800ECB6, 0x0800ECCC, 0x0800EEF8
DECLARATION = 'var Registers:array[0..3] of DWord; absolute 0x40013808; volatile; sfr;'
PROGRAM = f'''program SfrArrayProbe;
const PortA = 0;
{DECLARATION}
var Results: array[0..2] of DWord;
function Read(Index:Byte):DWord;
begin result:=Registers[Index]; end;
begin
  Registers[15 div 4] := Registers[15 div 4] and not($F shl ((15 mod 4)*4));
  Registers[15 div 4] := Registers[15 div 4] or (PortA shl ((15 mod 4)*4));
  Results[0] := Read(0);
  Results[1] := Read(3);
  Results[2] := $600D0075;
  while true do;
end.
'''


def trace(image, start, stop, seed, marker_address=None):
    cpu = build_machine(image)
    store(cpu,FIRST,0x1234)
    store(cpu,LAST,seed)
    events = []

    def observe(machine,operation,address,width,value,_context):
        assigned = None if operation == UC_MEM_READ else value
        if FIRST <= address <= LAST:
            events.append((address,width,assigned))
        if address == marker_address and assigned == MARKER:
            machine.emu_stop()

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,observe)
    cpu.emu_start(start|1,stop,count=500000 if marker_address is not None else 40)
    return events,cpu


def main():
    directory = WORK/'inputs'
    directory.mkdir(parents=True,exist_ok=True)
    source = write(directory/(NAME+'.mpas'),PROGRAM)
    archive = native({'syscfg':(ARCHIVED_START,ARCHIVED_END,(ARCHIVED_LITERAL,))},
                     listing=LISTING,checksum=LISTING_SHA)
    fixtures = (0,0x4321,0xFFFF)
    expected = {}
    for seed in fixtures:
        events,_ = trace(archive,ARCHIVED_START,ARCHIVED_END,seed)
        assert events == [(LAST,4,None),(LAST,4,seed&0xFFF)]*2, events
        expected[seed] = events
    report = {}
    for profile in ('debug','release'):
        out = WORK/profile
        built = apc.build(source,[],out,profile,target=TARGET)
        image = (out/(NAME+'.bin')).read_bytes()
        symbols = read_symbols(out/(NAME+'.symbols.txt'))
        address, = (value for name,value in symbols.items() if name.endswith('_$$_RESULTS'))
        _, reset = struct.unpack_from('<II',image)
        cases = {}
        for seed in fixtures:
            events,cpu = trace(image,reset,0,seed,address+8)
            assert events[:4] == expected[seed], (profile,seed,events)
            assert events[4:] == [(FIRST,4,None),(LAST,4,None)], events
            assert struct.unpack('<III',cpu.mem_read(address,12)) == (0x1234,seed&0xFFF,MARKER)
            cases[hex(seed)] = events
        report[profile] = {'flashBytes':built['flashBytes'], 'sha256':built['sha256'], 'cases':cases}
        print(profile,'matched three native traces and indexed endpoint reads')
    for target,declaration in (
        ('STM32H743VI',DECLARATION),
        (TARGET,DECLARATION.replace('13808','1380A')),
        (TARGET,DECLARATION.replace('13808','1380C')),
        (TARGET,DECLARATION.replace('0..3','0..4')),
        (TARGET,'procedure P; '+DECLARATION+' begin end;'),
        (TARGET,'type DWord=Word; '+DECLARATION),
    ):
        try:
            translate('program Rejected; '+declaration+' begin end.',target=target)
        except CompatibilityError as error:
            assert error.code == 'MP005', error
        else:
            raise AssertionError((target,declaration))
    (WORK/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
