"""Check every RAM access of byte selectors in a VAR integer record."""

import json

import apc
from compat.targets import get_target
from run_f767_goz_uart import EXIT, build_machine, read_symbols
from run_goz_g2t_strtofloat import AERO_REFERENCE, read_aero_archive
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1


WORK = apc.ROOT / 'build/f767-var-record-bytes'
NAME = 'RecordBytesProbe'
TARGET = get_target('STM32F767ZI')
DATA, RECORD = 0x20022000, 0x20022100
HEADER = 'procedure StorePayload(var Frame: TDrivePayload; var Payload: TPayload);'
TYPES = '''unit PayloadTypes;
type
  TPayload = array[0..7] of Byte;
  TDrivePayload = record
    Before: array[0..7] of Byte;
    Status: Word;
    Current: Integer;
    Velocity: LongInt;
    After: DWord;
  end;
implementation end.
'''
STORE = f'''unit StoreFields;
uses PayloadTypes;
{HEADER}
implementation
{HEADER}
begin
  Lo(Frame.Status)     := Payload[0];
  Hi(Frame.Status)     := Payload[1];
  Lo(Frame.Current)    := Payload[2];
  Hi(Frame.Current)    := Payload[3];
  Lo(Frame.Velocity)      := Payload[4];
  Hi(Frame.Velocity)      := Payload[5];
  Higher(Frame.Velocity)  := Payload[6];
  Highest(Frame.Velocity) := Payload[7];
end;
end.
'''
PROGRAM = '''program RecordBytesProbe;
uses PayloadTypes, StoreFields;
var Frame: TDrivePayload; Payload: TPayload;
begin
  StorePayload(Frame,Payload);
  while true do;
end.
'''


def verify(image, start, stop):
    cpu = build_machine(image)
    trace = []

    def memory(_cpu, access, address, width, value, _argument):
        if DATA <= address < DATA + 8 or RECORD <= address < RECORD + 20:
            trace.append((access == UC_MEM_READ, address, width, value))

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, memory)
    for seed in range(32):
        payload = bytes((seed * 11 + i * 31) & 0xFF for i in range(8))
        cpu.mem_write(DATA,payload)
        cpu.mem_write(RECORD,b'\xa5' * 20)
        cpu.reg_write(UC_ARM_REG_R0,RECORD)
        cpu.reg_write(UC_ARM_REG_R1,DATA)
        cpu.reg_write(UC_ARM_REG_LR,EXIT | 1)
        trace.clear()
        cpu.emu_start(start | 1,stop,count=500)
        assert cpu.reg_read(UC_ARM_REG_PC) == stop
        expected = [entry for i, value in enumerate(payload)
                    for entry in ((True,DATA + i,1,0),(False,RECORD + 8 + i,1,value))]
        assert trace == expected, (seed,trace)
        assert cpu.mem_read(RECORD,20) == b'\xa5'*8 + payload + b'\xa5'*4
    return 32


def main():
    directory = WORK / 'inputs'
    directory.mkdir(parents=True,exist_ok=True)
    inputs = []
    for stem, text in ((NAME,PROGRAM),('PayloadTypes',TYPES),('StoreFields',STORE)):
        path = directory / f'{stem}.mpas'
        path.write_bytes(text.replace('\n','\r\n').encode('ascii'))
        inputs.append(path)
    native = verify(read_aero_archive(AERO_REFERENCE),0x08002386,0x080023DE)
    report = {'hardwareTested':False, 'nativeTraces':native, 'profiles':{}}
    for profile in ('debug','release'):
        out = WORK / profile
        meta = apc.build(inputs[0],inputs[1:],out,profile,target=TARGET.name)
        symbols = read_symbols(out / f'{NAME}.symbols.txt')
        address, = (value for label,value in symbols.items() if label.startswith('STOREFIELDS_$$_STOREPAYLOAD$'))
        cases = verify((out / f'{NAME}.bin').read_bytes(),address,EXIT)
        report['profiles'][profile] = {'flashBytes':meta['flashBytes'], 'traces':cases,
                                       'sha256':meta['sha256']}
        print(profile,cases,'exact byte traces match Aero15t')
    (WORK / 'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
