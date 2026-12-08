unit MikroDMA1StartF401;
{$mode objfpc}{$H-}{$B-}
{$if not (defined(FPC_MCU_STM32F401CC) or defined(FPC_MCU_STM32F401RC) or defined(FPC_MCU_STM32F401RE))}
  {$fatal MikroDMA1StartF401 requires an STM32F401CC/RC/RE target}
{$endif}

interface

procedure APCStartTimer3DMA1(Buffer1, Buffer2, Buffer3, Buffer4: Pointer; Count: LongWord);

implementation

uses MikroDMA1BuffersF401, MikroTIM3RegistersF401;

const
  TIM3CR1 = $00 div 4;
  TIM3CR2 = $04 div 4;
  TIM3DIER = $0C div 4;
  CCMask = $1E00;
  CCR1 = $40000434;
  StreamOrder: array[0..3] of Byte = (4, 5, 7, 2);
  StreamAliasStride = $18 * 8;
  StreamConfig = $0A002D40;  { Channel 5, circular incrementing halfwords to peripheral. }
  Stream4HalfTransfer = $08;
  LowErrors = $0D shl 16;
  HighErrors = $0D or ($0D shl 6) or ($0D shl 22);
  LowFlags = $3D shl 16;
  HighFlags = $3D or ($3D shl 6) or ($3D shl 22);

type
  TDMA1StreamRegisters = record
    CR, NDTR, PAR, M0AR, M1AR, FCR: LongWord;
  end;

var
  { Numeric absolute references preserve volatile accesses in the pinned compiler. }
  DMA1Streams: array[0..7] of TDMA1StreamRegisters absolute $40026010;
  DMA1StatusLow: LongWord absolute $40026000;
  DMA1StatusHigh: LongWord absolute $40026004;
  DMA1ClearLow: LongWord absolute $40026008;
  DMA1ClearHigh: LongWord absolute $4002600C;
  { The first element is S0CR.EN in the peripheral bit-band alias range. }
  DMA1Aliases: array[0..7*StreamAliasStride] of LongWord absolute $424C0200;

procedure CompleteDMA1Start; assembler; nostackframe;
asm
  dsb
end;

procedure APCStartTimer3DMA1(Buffer1, Buffer2, Buffer3, Buffer4: Pointer; Count: LongWord);
var Buffers: array[0..3] of LongWord;
    Index, Stream, Required, Requests: LongWord;
begin
  if (Count = 0) or (Count > $FFFF) then Halt(217);
  Buffers[0] := PtrUInt(Buffer1);
  Buffers[1] := PtrUInt(Buffer2);
  Buffers[2] := PtrUInt(Buffer3);
  Buffers[3] := PtrUInt(Buffer4);
  for Index := 0 to 3 do
    if not APCValidDMA1WordRange(Buffers[Index], 2*Count) then Halt(217);

  { Keep the counter stopped and validate every stream before any mutation. }
  if APCTIM3Registers[TIM3CR1] and $07 <> $04 then Halt(217); { CEN/UDIS clear, URS set. }
  if APCTIM3Registers[TIM3CR2] and $08 = 0 then Halt(217);    { CCDS set. }
  Requests := APCTIM3Registers[TIM3DIER];
  if Requests and CCMask <> CCMask then Halt(217);
  for Index := 0 to 3 do begin
    Stream := StreamOrder[Index];
    Required := StreamConfig;
    if Index = 0 then Required := Required or Stream4HalfTransfer;
    if DMA1Streams[Stream].CR <> Required then Halt(217);
    if DMA1Streams[Stream].FCR and $84 <> 0 then Halt(217); { Direct mode and no FIFO error IRQ. }
    if DMA1Streams[Stream].PAR <> CCR1+4*Index then Halt(217);
    if DMA1Streams[Stream].M0AR <> Buffers[Index] then Halt(217);
  end;
  if DMA1StatusLow and LowErrors <> 0 then Halt(217);
  if DMA1StatusHigh and HighErrors <> 0 then Halt(217);

  APCTIM3Registers[TIM3DIER] := Requests and not CCMask;
  for Index := 0 to 3 do
    DMA1Streams[StreamOrder[Index]].NDTR := Count;
  DMA1ClearLow := LowFlags;
  DMA1ClearHigh := HighFlags;
  CompleteDMA1Start;
  for Index := 0 to 3 do
    DMA1Aliases[StreamOrder[Index]*StreamAliasStride] := 1;
  CompleteDMA1Start;
  APCTIM3Registers[TIM3DIER] := Requests;
  CompleteDMA1Start;
  APCTIM3Aliases[0] := 1;
end;

end.
