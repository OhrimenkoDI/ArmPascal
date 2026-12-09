unit MikroDMABuffersF401;
{$mode objfpc}{$H-}{$B-}
{$if not (defined(FPC_MCU_STM32F401CC) or defined(FPC_MCU_STM32F401RC) or defined(FPC_MCU_STM32F401RE))}
  {$fatal MikroDMABuffersF401 requires an STM32F401CC/RC/RE target}
{$endif}

interface

{ Used by validated legacy lowering with a module-level Char buffer. }
procedure APCProgramDMA2Buffer(Stream: LongWord; Buffer: Pointer; Capacity, Count: LongWord);
function APCCheckDMA2CopyCount(Destination, Source: Pointer; Capacity, Count: LongWord): Word; inline;
procedure APCCopyDMA2Buffer(Destination, Source: Pointer; Capacity, Count: LongWord);
procedure APCStartDMA2Buffer(Stream: LongWord; Buffer: Pointer; Capacity, Count: LongWord);

implementation

uses MikroDMAConfigF401;

const
  SramStart = $20000000;
  FlashStart = $08000000;
  DMA2Stream0 = $40026410;
  USART1Data = $40011004;
{$ifdef FPC_MCU_STM32F401RE}
  SramEnd = $20018000;
  FlashEnd = $08080000;
{$else}
  SramEnd = $20010000;
  FlashEnd = $08040000;
{$endif}

type
  TDMA2StreamRegisters = record
    CR, NDTR, PAR, M0AR, M1AR, FCR: LongWord;
  end;
  PDMA2StreamRegisters = ^TDMA2StreamRegisters;

var
  { Absolute numeric registers retain volatile accesses in the pinned compiler. }
  DMA2Streams: array[0..7] of TDMA2StreamRegisters absolute DMA2Stream0;
  DMA2HighStatus: LongWord absolute $40026404;
  DMA2HighClear: LongWord absolute $4002640C;
  USART1Control1: LongWord absolute $4001100C;
  USART1Control3: LongWord absolute $40011014;

procedure CompleteStreamSetup; assembler; nostackframe;
asm
  dsb
end;

function InRange(Address, Count, StartAddress, EndAddress: LongWord): Boolean;
begin
  Result := (Address >= StartAddress) and (Address < EndAddress) and (Count <= LongWord(EndAddress-Address));
end;

procedure CheckBuffer(Buffer: LongWord; Capacity, Count: LongWord);
begin
  if (Count = 0) or (Count > $FFFF) or (Count > Capacity) or
     not InRange(Buffer, Capacity, SramStart, SramEnd) then Halt(209);
end;

procedure APCProgramDMA2Buffer(Stream: LongWord; Buffer: Pointer; Capacity, Count: LongWord);
var Registers: PDMA2StreamRegisters;
begin
  CheckBuffer(PtrUInt(Buffer), Capacity, Count);
  if APCReadDMA2StreamEnable(Stream) <> 0 then Halt(209);
  Registers := @DMA2Streams[Stream];
  Registers^.M0AR := PtrUInt(Buffer);
  Registers^.NDTR := Count;
end;

function APCCheckDMA2CopyCount(Destination, Source: Pointer; Capacity, Count: LongWord): Word; inline;
var DestAddress, SourceAddress: LongWord;
begin
  DestAddress := PtrUInt(Destination);
  SourceAddress := PtrUInt(Source);
  CheckBuffer(DestAddress, Capacity, Count);
  if not (InRange(SourceAddress, Count, SramStart, SramEnd) or
          InRange(SourceAddress, Count, FlashStart, FlashEnd)) then Halt(209);
  if (SourceAddress < LongWord(DestAddress+Count)) and
     (DestAddress < LongWord(SourceAddress+Count)) then Halt(209);
  if (APCDMA2S7Control and 1) <> 0 then Halt(209);
  Result := Word(Count);
end;

procedure APCCopyDMA2Buffer(Destination, Source: Pointer; Capacity, Count: LongWord);
var CheckedCount: Word;
begin
  CheckedCount := APCCheckDMA2CopyCount(Destination, Source, Capacity, Count);
  { The guard proves ordinary SRAM/Flash ranges and disjoint buffers. }
  System.Move(PByte(Source)^, PByte(Destination)^, CheckedCount);
end;

procedure APCStartDMA2Buffer(Stream: LongWord; Buffer: Pointer; Capacity, Count: LongWord);
var Registers: PDMA2StreamRegisters;
    Required, UartEnable, UartDma, FlagShift, FlagBits: LongWord;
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
  { PL and TCIE may vary. Everything else, including EN, DBM and widths,
    must match the one verified byte-transfer policy. }
  Registers := @DMA2Streams[Stream];
  if ((Registers^.CR and not LongWord($00030010)) <> Required) or
     ((Registers^.FCR and $84) <> 0) or  { DMDIS and FEIE. }
     (Registers^.PAR <> USART1Data) or (Registers^.M0AR <> PtrUInt(Buffer)) or
     (Registers^.NDTR <> Count) then Halt(209);
  { A DMA byte must match an enabled UART 8-bit, no-parity data path. }
  if ((USART1Control1 and ($1400 or UartEnable)) <> UartEnable) or
     ((USART1Control3 and UartDma) = 0) then Halt(209);
  FlagBits := DMA2HighStatus shr FlagShift;
  if (FlagBits and $0D) <> 0 then Halt(209); { FEIF, DMEIF, TEIF. }
  DMA2HighClear := LongWord($3D) shl FlagShift; { W1C for this stream only. }
  CompleteStreamSetup;
  { The shift drops the peripheral base from the bit-band offset. }
  PLongWord($42000000 + (PtrUInt(Registers) shl 5))^ := 1;
end;

end.
