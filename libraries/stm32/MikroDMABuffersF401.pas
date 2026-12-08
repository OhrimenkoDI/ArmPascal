unit MikroDMABuffersF401;
{$mode objfpc}{$H-}{$B-}
{$if not (defined(FPC_MCU_STM32F401CC) or defined(FPC_MCU_STM32F401RC) or defined(FPC_MCU_STM32F401RE))}
  {$fatal MikroDMABuffersF401 requires an STM32F401CC/RC/RE target}
{$endif}

interface

{ Used by validated legacy lowering with a module-level Char buffer. }
procedure APCProgramDMA2Buffer(Stream: LongWord; Buffer: Pointer; Capacity, Count: LongWord);
function APCCheckDMA2CopyCount(Destination, Source: Pointer; Capacity, Count: LongWord): Word;

implementation

uses MikroDMAConfigF401;

const
  SramStart = $20000000;
  FlashStart = $08000000;
{$ifdef FPC_MCU_STM32F401RE}
  SramEnd = $20018000;
  FlashEnd = $08080000;
{$else}
  SramEnd = $20010000;
  FlashEnd = $08040000;
{$endif}

procedure StoreRegister(Address, Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

function InRange(Address, Count, StartAddress, EndAddress: LongWord): Boolean;
begin
  Result := (Address >= StartAddress) and (Address < EndAddress) and (Count <= EndAddress-Address);
end;

procedure CheckBuffer(Buffer: LongWord; Capacity, Count: LongWord);
begin
  if (Count = 0) or (Count > $FFFF) or (Count > Capacity) or
     not InRange(Buffer, Capacity, SramStart, SramEnd) then Halt(209);
end;

procedure APCProgramDMA2Buffer(Stream: LongWord; Buffer: Pointer; Capacity, Count: LongWord);
var Control: LongWord;
begin
  CheckBuffer(PtrUInt(Buffer), Capacity, Count);
  if APCReadDMA2StreamEnable(Stream) <> 0 then Halt(209);
  Control := $40026410 + Stream*$18;
  StoreRegister(Control+$0C, PtrUInt(Buffer));
  StoreRegister(Control+$04, Count);
end;

function APCCheckDMA2CopyCount(Destination, Source: Pointer; Capacity, Count: LongWord): Word;
var DestAddress, SourceAddress: LongWord;
begin
  DestAddress := PtrUInt(Destination);
  SourceAddress := PtrUInt(Source);
  CheckBuffer(DestAddress, Capacity, Count);
  if not (InRange(SourceAddress, Count, SramStart, SramEnd) or
          InRange(SourceAddress, Count, FlashStart, FlashEnd)) then Halt(209);
  if (SourceAddress < DestAddress+Count) and (DestAddress < SourceAddress+Count) then Halt(209);
  if APCReadDMA2StreamEnable(7) <> 0 then Halt(209);
  Result := Word(Count);
end;

end.
