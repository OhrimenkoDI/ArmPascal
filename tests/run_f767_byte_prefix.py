"""Check the legacy prefix view using neutral in-memory packet records."""

import json
import struct

from unicorn import UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2

import apc
from audit_aero15t_dtcm_startup import LISTING, LISTING_SHA
from audit_aero15t_dtcm_types import project_modules
from compat.aero15t_dtcm import type_declarations
from compat.corpus import sha
from compat.frontend import tokenize
from compat.goz_f767_prefix import aero_packet_edits, helper_edits
from run_crc16 import SOURCES, crc16
from run_dma_config import write
from run_f767_goz_uart import EXIT, build_machine, read_symbols
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/f767-byte-prefix'
COPY = apc.ROOT / 'legacy-snapshots/autonomy-20261206/Aero15t/Libs/uCRC16.mpas'
TARGET = 'STM32F767ZI'
NAME = 'BytePrefixProbe'
PREFIX = b'7SAMPLE'
PREFIX_START = 0x0800208C
WIDTH = 64
PROGRAM = '''program BytePrefixProbe;
uses PrefixConsumer;
begin
  MasterRealtimePult;
  while true do;
end.
'''
HELPER = '''unit PrefixHelper;
function TestFirstStr(b:Byte; var st1,st2:String):Boolean;
implementation
function TestFirstStr(b:Byte; var st1,st2:String):Boolean;
var i:Byte;
begin
  Result:=True;
  for i:=0 to b-1 do
    Result:=Result and (st1[i]=st2[i]);
end;
end.
'''
CONSUMER = '''unit PrefixConsumer;
uses PrefixHelper, uCRC16;
procedure MasterRealtimePult;
type
@WIRE_TYPES@
  TSRL1Pack = Probe_tsrl1pack;
  TState = record
    LeftGuard:DWord;
    SRL1Pack:TSRL1Pack;
    RightGuard:DWord;
  end;
var MainVar:TState;
    PultRUbuf:array[1400] of Byte;
    PultRUCount:Word;
    PultRUDataFull:Boolean;
    TimerPultData:Word;
implementation
var crc16Buf,crc16cal:Word;
procedure MasterRealtimePult();
var BufString:^String[255];
begin
  if not PultRUDataFull then exit;
  PultRUDataFull:=false;
  memcpy(@crc16Buf,@PultRUbuf[PultRUCount-2],2);
  crc16cal:=crc161(@PultRUbuf[0],PultRUCount-2);
  if crc16Buf<>crc16cal then exit;
  BufString:=@PultRUbuf[0];
  if TestFirstStr(7,'7SAMPLE',BufString^) then begin
    TimerPultData:=25;
    memcpy(@MainVar.SRL1Pack.Head[1],@PultRUbuf[0],SizeOf(TSRL1Pack));
  end;
end;
end.
'''


def source_edits(source, name, transform):
    tokens = [token for token in tokenize(source,name) if token.kind not in ('comment','space')]
    for first,last,replacement in sorted(transform(tokens),reverse=True):
        source = source[:first]+replacement+source[last:]
    return source


def native_prefix(image,prefix,sample):
    cpu = build_machine(image)
    lhs, rhs = 0x20000100, 0x20000200
    cpu.mem_write(lhs,prefix)
    cpu.mem_write(rhs,sample[:len(prefix)])
    for reg,value in ((UC_ARM_REG_R0,len(prefix)),(UC_ARM_REG_R1,lhs),(UC_ARM_REG_R2,rhs)):
        cpu.reg_write(reg,value)
    cpu.emu_start(PREFIX_START|1,EXIT,count=300)
    assert cpu.reg_read(UC_ARM_REG_PC) == EXIT
    return bool(cpu.reg_read(UC_ARM_REG_R0))


def sample(prefix):
    payload = prefix + bytes((i*37+11)&255 for i in range(WIDTH-len(prefix)-2))
    return payload+struct.pack('<H',crc16(payload))


def run(image,symbols,packet,count,expected):
    cpu = build_machine(image)
    base = 'U_$PREFIXCONSUMER_$$_'
    buffer = symbols[base+'PULTRUBUF']
    count_address = symbols[base+'PULTRUCOUNT']
    flag = symbols[base+'PULTRUDATAFULL']
    timer = symbols[base+'TIMERPULTDATA']
    output = symbols[base+'MAINVAR']
    routine, = (value for name,value in symbols.items() if name.endswith('_$$_MASTERREALTIMEPULT'))
    original = b'\x19'*4+b'\x5A'*WIDTH+b'\x91'*4
    cpu.mem_write(output,original)
    cpu.mem_write(buffer,packet)
    cpu.mem_write(count_address,struct.pack('<H',count))
    cpu.mem_write(flag,b'\x01')
    reads = []

    def observe(_cpu,_op,address,width,_value,_context):
        if buffer <= address < buffer+1400:
            reads.append((address-buffer,width))

    cpu.hook_add(UC_HOOK_MEM_READ,observe)
    cpu.emu_start(routine|1,EXIT,count=20000)
    assert cpu.reg_read(UC_ARM_REG_PC) == EXIT
    assert cpu.mem_read(flag,1) == b'\x00'
    if expected:
        assert cpu.mem_read(output,len(original)) == original[:4]+packet+original[-4:]
        assert cpu.mem_read(timer,2) == b'\x19\x00'
    else:
        assert cpu.mem_read(output,len(original)) == original
        assert cpu.mem_read(timer,2) == b'\x00\x00'
    if count < WIDTH or count > 1400:
        assert not reads, reads
    else:
        assert reads and all(offset+width <= count for offset,width in reads), reads
        assert [offset for offset,width in reads if width == 1][:2] == [count-2,count-1], reads[:4]
    return len(reads)


def main():
    directory = WORK/'inputs'
    directory.mkdir(parents=True,exist_ok=True)
    layout = type_declarations(project_modules())
    wire = '\n'.join(layout[name][1] for name in ('Probe_tarrayofchar','Probe_tsrl1pack'))
    sources = write(directory/(NAME+'.mpas'),PROGRAM), [
        write(directory/'PrefixHelper.mpas',source_edits(HELPER,'PrefixHelper.mpas',helper_edits)),
        write(directory/'PrefixConsumer.mpas',
              source_edits(CONSUMER.replace('@WIRE_TYPES@',wire),'PrefixConsumer.mpas',aero_packet_edits)),
        COPY,
    ]
    assert sha(COPY) == SOURCES['Aero15t']
    good, different = sample(PREFIX), sample(b'8SAMPLE')
    invalid_crc = good[:-1]+bytes([good[-1]^1])
    image = native({'prefix':(PREFIX_START,0x080020D2,())},listing=LISTING,checksum=LISTING_SHA)
    assert native_prefix(image,PREFIX,good)
    assert not native_prefix(image,PREFIX,different)
    cases = (
        ('matching',good,64,True), ('prefix-differs',different,64,False),
        ('crc-differs',invalid_crc,64,False),
        ('empty',good,0,False), ('under-crc',good,1,False),
        ('short-record',good,63,False), ('over-capacity',good,1401,False),
    )
    report = {}
    for profile in ('debug','release'):
        out = WORK/profile
        built = apc.build(*sources,out,profile,target=TARGET)
        symbols = read_symbols(out/(NAME+'.symbols.txt'))
        image = (out/(NAME+'.bin')).read_bytes()
        reads = {name:run(image,symbols,packet,count,expected) for name,packet,count,expected in cases}
        report[profile] = {'flashBytes':built['flashBytes'], 'sha256':built['sha256'], 'reads':reads}
        print(profile,'native comparison, CRC, exact record copy and four length guards passed')
    (WORK/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
