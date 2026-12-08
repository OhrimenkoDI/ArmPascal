unit MikroDMABuffersF401;
{$mode objfpc}{$H-}{$B-}
{$if not (defined(FPC_MCU_STM32F401CC) or defined(FPC_MCU_STM32F401RC) or defined(FPC_MCU_STM32F401RE))}
  {$fatal MikroDMABuffersF401 requires an STM32F401CC/RC/RE target}
{$endif}

interface

{ Used by validated legacy lowering with a module-level Char buffer. }
procedure APCProgramDMA2Buffer(Stream: LongWord; Buffer: Pointer; Capacity, Count: LongWord);
function APCCheckDMA2CopyCount(Destination, Source: Pointer; Capacity, Count: LongWord): Word;
procedure APCStartDMA2Buffer(Stream: LongWord; Buffer: Pointer; Capacity, Count: LongWord);

implementation

uses MikroDMAConfigF401;

const
  SramStart = $20000000;
  FlashStart = $08000000;
  DMA2HighStatus = $40026404;
  DMA2HighClear = $4002640C;
  USART1Data = $40011004;
  USART1Control1 = $4001100C;
  USART1Control3 = $40011014;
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

function LoadRegister(Address: LongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

procedure CompleteStreamSetup; assembler; nostackframe;
asm
  dsb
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

procedure APCStartDMA2Buffer(Stream: LongWord; Buffer: Pointer; Capacity, Count: LongWord);
var Control, Required, UartEnable, UartDma, FlagShift, FlagBits: LongWord;
begin
  CheckBuffer(PtrUInt(Buffer), Capacity, Count);
  case Stream of
    5: begin
      Required := $08000500; { CHSEL=4, MINC, CIRC, peripheral-to-memory. }
      UartEnable := $2004; { UE and RE. }
      UartDma := $40;
      FlagShift := 6;
    end;
    7: begin
      Required := $08000440; { CHSEL=4, MINC, normal memory-to-peripheral. }
      UartEnable := $2008; { UE and TE. }
      UartDma := $80;
      FlagShift := 22;
    end;
  else
    Halt(209);
  end;
  Control := $40026410 + Stream*$18;
  { PL and TCIE may vary. Everything else, including EN, DBM and widths,
    must match the one verified byte-transfer policy. }
  if (LoadRegister(Control) and not LongWord($00030010)) <> Required then Halt(209);
  if (LoadRegister(Control+$14) and $84) <> 0 then Halt(209); { DMDIS and FEIE. }
  if LoadRegister(Control+$08) <> USART1Data then Halt(209);
  if LoadRegister(Control+$0C) <> PtrUInt(Buffer) then Halt(209);
  if LoadRegister(Control+$04) <> Count then Halt(209);
  { A DMA byte must match an enabled UART 8-bit, no-parity data path. }
  if (LoadRegister(USART1Control1) and ($1400 or UartEnable)) <> UartEnable then Halt(209);
  if (LoadRegister(USART1Control3) and UartDma) = 0 then Halt(209);
  FlagBits := LoadRegister(DMA2HighStatus) shr FlagShift;
  if (FlagBits and $0D) <> 0 then Halt(209); { FEIF, DMEIF, TEIF. }
  StoreRegister(DMA2HighClear, LongWord($3D) shl FlagShift); { W1C for this stream only. }
  CompleteStreamSetup;
  StoreRegister($42000000 + (Control-$40000000)*32, 1);
end;

end.
