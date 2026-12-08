unit MikroDMA1BuffersF401;
{$mode objfpc}{$H-}{$B-}
{$if not (defined(FPC_MCU_STM32F401CC) or defined(FPC_MCU_STM32F401RC) or defined(FPC_MCU_STM32F401RE))}
  {$fatal MikroDMA1BuffersF401 requires an STM32F401CC/RC/RE target}
{$endif}

interface

procedure APCProgramDMA1Words(Stream: LongWord; Buffer: Pointer; ByteSize, Capacity, Count: LongWord);
function APCValidDMA1WordRange(Address, ByteSize: LongWord): Boolean;

implementation

uses MikroDMA1ConfigF401;

const
  SramStart = $20000000;
{$ifdef FPC_MCU_STM32F401RE}
  SramEnd = $20018000;
{$else}
  SramEnd = $20010000;
{$endif}

procedure StoreRegister(Address, Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

function APCValidDMA1WordRange(Address, ByteSize: LongWord): Boolean;
begin
  Result := (Address and 1 = 0) and (Address >= SramStart) and (Address < SramEnd) and
            (ByteSize <= SramEnd-Address);
end;

procedure APCProgramDMA1Words(Stream: LongWord; Buffer: Pointer; ByteSize, Capacity, Count: LongWord);
var Address, Control: LongWord;
begin
  Address := PtrUInt(Buffer);
  if (Count = 0) or (Capacity > $FFFF) or (Count > Capacity) or
     (ByteSize <> 2*Capacity) or not APCValidDMA1WordRange(Address, ByteSize) then Halt(216);
  if APCReadDMA1StreamEnable(Stream) <> 0 then Halt(216);
  Control := $40026010+$18*Stream;
  StoreRegister(Control+$0C, Address);
  StoreRegister(Control+$04, Count);
end;

end.
