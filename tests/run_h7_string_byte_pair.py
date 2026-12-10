"""Check an audited Length guard and explicit Char digit arithmetic on H7."""

import json
import struct

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7)

import apc
from compat.targets import get_target
from run_f767_goz_uart import build_machine, read_symbols
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/h7-string-byte-pair'
NAME = 'StringBytePairProbe'
DATA, OUTPUT = 0x24003000, 0x24003100
TARGETS = ('STM32H743VI', 'STM32H723ZG')
CASES = [(index, size) for index in (0, 1, 2, 78, 79, 80, 254, 255) for size in (0, 1, 2, 79, 80)]
ARCHIVES = {
    'RoketPas': ('d67465c62a068c523e99286c8f271e8bc7cfd03821703ae7b8695a110982adf4',
                 0x0801086E, 0x08010880, 0x08010876, (0x080108E0,), UC_ARM_REG_R5),
    'RFGrountH743': ('06d5d3337a903b0c766386c20c22446910b9cc67a41baa122748ccb8e70b3779',
                     0x080045B0, 0x080045C2, 0x080045B8, (), UC_ARM_REG_R6),
}
SOURCE = '''program StringBytePairProbe;
const PrefixLength = 8;
var InputText: string[80];
    Parsed, Visits: Byte;

function Nibble(Octet: Byte; var Value: Byte): Boolean;
begin Value := Octet and $F; Result := True; end;

function ParsePair(First: Byte; var Text: string[80]; var Value: Byte): Boolean;
var HighNibble, LowNibble: Byte;
begin
  Result := False;
  Value := 0;
  if First + 1 >= Length(Text) then Exit;
  if not Nibble(Text[First], HighNibble) then Exit;
  if not Nibble(Text[First + 1], LowNibble) then Exit;
  Value := (HighNibble shl 4) or LowNibble;
  Result := True;
end;

function OddTail(Position: Byte; var Text: string[80]): Boolean;
begin
  Result := False;
  if ((Length(Text) - Position) and 1) <> 0 then begin
    Visits := Visits + 1;
    Result := True;
  end;
end;

function ExactHeader(var Text: string[80]): Boolean;
begin
  Result := False;
  if (Length(Text) = PrefixLength + 2) then Result := True;
end;

function CountTail(Position: Byte; var Text: string[80]): Byte;
begin
  Result := 0;
  while Position < Length(Text) do begin
    Position := Position + 1;
    Result := Result + 1;
  end;
end;

procedure PadHeader(var Text: string[80]);
begin
  while Length(Text) < 25 do
    Text := Text + ' ';
end;

function Glyph(Value: Byte): Char;
begin
  Value := Value and $F;
  if Value < 10 then Result := Char(Byte('0') + Value)
  else Result := Char(Byte('A') + Value - 10);
end;

begin
  if ParsePair(0,InputText,Parsed) then
    System.PByte($24003100)^ := Parsed;
  System.PByte($24003101)^ := Byte(Glyph(Parsed));
  System.PByte($24003102)^ := Ord(OddTail(79,InputText));
  System.PByte($24003103)^ := Ord(ExactHeader(InputText));
  System.PByte($24003104)^ := CountTail(0,InputText);
  PadHeader(InputText);
  while true do;
end.
'''


def archived():
    report = {}
    base = apc.ROOT / 'legacy-snapshots/listings-20261207'
    for name, (digest, first, stop, call, literals, reg) in ARCHIVES.items():
        listing = base / name / (name + '.lst')
        cpu = build_machine(native({'guard': (first, stop, literals)}, listing=listing, checksum=digest))
        length = []

        def intercept(machine, _address, _width, _context):
            machine.reg_write(UC_ARM_REG_R0, length[0])
            machine.reg_write(UC_ARM_REG_PC, (call + 4) | 1)

        cpu.hook_add(UC_HOOK_CODE, intercept, begin=call, end=call)
        differences = []
        for index, size in CASES:
            length[:] = [size]
            cpu.reg_write(reg, index)
            cpu.emu_start(first | 1, stop, count=60)
            assert cpu.reg_read(UC_ARM_REG_PC) == stop
            exits = bool(cpu.reg_read(UC_ARM_REG_XPSR) & (1 << 29))
            assert exits == ((index + 1) & 0xFF >= size)
            if exits != (index + 1 >= size):
                differences.append((index, size))
        assert differences == [(255, size) for size in (1, 2, 79, 80)]
        report[name] = differences
    return report


def observe(out, target):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for address, size in ((target.flash_base, target.flash_bytes), (target.ram_base, target.ram_bytes),
                          (0xE000E000, 0x2000)):
        cpu.mem_map(address, size)
    image = (out / (NAME + '.bin')).read_bytes()
    cpu.mem_write(target.flash_base, image)
    stack, _ = struct.unpack_from('<II', image)
    symbols = read_symbols(out / (NAME + '.symbols.txt'))
    parse, = (value for name, value in symbols.items() if '_$$_PARSEPAIR$' in name)
    glyph, = (value for name, value in symbols.items() if name.endswith('_$$_GLYPH$BYTE$$CHAR'))
    odd, = (value for name, value in symbols.items() if '_$$_ODDTAIL$' in name)
    header, = (value for name, value in symbols.items() if '_$$_EXACTHEADER$' in name)
    tail, = (value for name, value in symbols.items() if '_$$_COUNTTAIL$' in name)
    pad, = (value for name, value in symbols.items() if '_$$_PADHEADER$' in name)
    stop = target.flash_base + target.flash_bytes - 4
    reads = []

    def memory(_cpu, _access, address, width, _value, _context):
        assert width == 1
        reads.append(address-DATA)

    cpu.hook_add(UC_HOOK_MEM_READ, memory, begin=DATA, end=DATA+255)

    def call(entry, value):
        cpu.reg_write(UC_ARM_REG_R0, value)
        cpu.reg_write(UC_ARM_REG_SP, stack)
        cpu.reg_write(UC_ARM_REG_LR, stop | 1)
        cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
        cpu.emu_start(entry | 1, stop, count=100_000)
        assert cpu.reg_read(UC_ARM_REG_PC) == stop
        return cpu.reg_read(UC_ARM_REG_R0) & 0xFF

    for index, size in CASES:
        chars = bytes(0x41 + (i % 7) for i in range(size))
        cpu.mem_write(DATA, chars + b'\x00' + b'\xF5' * (255-size))
        cpu.mem_write(OUTPUT, b'\xFF')
        cpu.reg_write(UC_ARM_REG_R1, DATA)
        cpu.reg_write(UC_ARM_REG_R2, OUTPUT)
        reads.clear()
        fits = index + 1 < size
        assert bool(call(parse, index)) == fits, (index, size, reads)
        value = (chars[index] & 15) * 16 + (chars[index+1] & 15) if fits else 0
        assert cpu.mem_read(OUTPUT, 1)[0] == value
        assert reads == list(range(size+1)) + ([index, index+1] if fits else []), (index, size, reads)

    for index, size in CASES:
        cpu.mem_write(DATA, b'A' * size + b'\x00')
        cpu.reg_write(UC_ARM_REG_R1, DATA)
        assert bool(call(odd, index)) == bool((size - index) & 1)
    for index, size in CASES:
        cpu.mem_write(DATA, b'A' * size + b'\x00')
        cpu.reg_write(UC_ARM_REG_R1, DATA)
        reads.clear()
        assert call(tail, index) == max(size-index, 0)
        assert reads == list(range(size+1)) * (max(size-index, 0) + 1)
    for size in (0, 9, 10, 11, 80):
        cpu.mem_write(DATA, b'A' * size + b'\x00')
        assert bool(call(header, DATA)) == (size == 10)
    for size in (0, 9, 24, 25, 26, 80):
        before = b'A' * size + b'\x00' + b'\xF5' * (80-size)
        cpu.mem_write(DATA, before)
        call(pad, DATA)
        expected = b'A' * size + b' ' * max(25-size, 0) + b'\x00'
        assert bytes(cpu.mem_read(DATA, 81)) == expected + before[len(expected):]
    expected_glyphs = b'0123456789ABCDEF' * 16
    assert bytes(call(glyph, value) for value in range(256)) == expected_glyphs


def main():
    report = {'legacyDifferences': archived(), 'targets': {}}
    WORK.mkdir(parents=True, exist_ok=True)
    source = WORK / (NAME + '.mpas')
    source.write_bytes(SOURCE.replace('\n', '\r\n').encode('ascii'))
    for name in TARGETS:
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            result = apc.build(source, [], out, profile, target=name)
            observe(out, get_target(name))
            report['targets'][name + '/' + profile] = {'rangeCases': len(CASES), 'loopCases': len(CASES), 'glyphs': 256, 'sha256': result['sha256']}
            print(name, profile, len(CASES), 'bounds cases and 256 Char values pass', flush=True)
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
