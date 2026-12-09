unit MikroDMA1StartF401;
{$mode objfpc}{$H-}{$B-}
{$if not (defined(FPC_MCU_STM32F401CC) or defined(FPC_MCU_STM32F401RC) or defined(FPC_MCU_STM32F401RE))}
  {$fatal MikroDMA1StartF401 requires an STM32F401CC/RC/RE target}
{$endif}

interface

procedure APCStartTimer3DMA1(Buffer1, Buffer2, Buffer3, Buffer4: Pointer; Count: LongWord);

implementation

uses MikroDMA1BuffersF401, MikroDMA1ConfigF401, MikroTIM3RegistersF401;

const
  TIM3CR1 = $00 div 4;
  TIM3CR2 = $04 div 4;
  TIM3DIER = $0C div 4;
  CCMask = $1E00;
  CCR1 = $40000434;
  StreamOrder: array[0..3] of Byte = (4, 5, 7, 2);
  StreamConfig = $0A002D40;  { Channel 5, circular incrementing halfwords to peripheral. }
  Stream4HalfTransfer = $08;
  LowErrors = $0D shl 16;
  HighErrors = $0D or ($0D shl 6) or ($0D shl 22);
  LowFlags = $3D shl 16;
  HighFlags = $3D or ($3D shl 6) or ($3D shl 22);

var
  DMA1StatusLow: LongWord absolute $40026000;
  DMA1StatusHigh: LongWord absolute $40026004;
  DMA1ClearLow: LongWord absolute $40026008;
  DMA1ClearHigh: LongWord absolute $4002600C;

procedure CompleteDMA1Start; assembler; nostackframe;
asm
  dsb
end;

procedure APCStartTimer3DMA1(Buffer1, Buffer2, Buffer3, Buffer4: Pointer; Count: LongWord);
var Buffers: array[0..3] of LongWord;
    Registers: ^TDMA1StreamRegisters;
    Index, ByteSize, Required, Requests: LongWord;
begin
  if (Count = 0) or (Count > $FFFF) then Halt(217);
  Buffers[0] := PtrUInt(Buffer1);
  Buffers[1] := PtrUInt(Buffer2);
  Buffers[2] := PtrUInt(Buffer3);
  Buffers[3] := PtrUInt(Buffer4);
  ByteSize := 2*Count;
  for Index := 0 to 3 do
    if not APCValidDMA1WordRange(Buffers[Index], ByteSize) then Halt(217);

  { Keep the counter stopped and validate every stream before any mutation. }
  { CEN and UDIS clear, URS and CCDS set. }
  if (APCTIM3Registers[TIM3CR1] and $07 <> $04) or
     (APCTIM3Registers[TIM3CR2] and $08 = 0) then Halt(217);
  Requests := APCTIM3Registers[TIM3DIER];
  if Requests and CCMask <> CCMask then Halt(217);
  for Index := 0 to 3 do begin
    Registers := @APCDMA1Streams[StreamOrder[Index]];
    Required := StreamConfig;
    if Index = 0 then Required := Required or Stream4HalfTransfer;
    { FCR must select direct mode with the FIFO error IRQ disabled. }
    if (Registers^.CR <> Required) or (Registers^.FCR and $84 <> 0) or
       (Registers^.PAR <> CCR1+4*Index) or (Registers^.M0AR <> Buffers[Index]) then Halt(217);
  end;
  if (DMA1StatusLow and LowErrors <> 0) or (DMA1StatusHigh and HighErrors <> 0) then Halt(217);

  APCTIM3Registers[TIM3DIER] := Requests and not CCMask;
  for Index := 0 to 3 do
    APCDMA1Streams[StreamOrder[Index]].NDTR := Count;
  DMA1ClearLow := LowFlags;
  DMA1ClearHigh := HighFlags;
  CompleteDMA1Start;
  for Index := 0 to 3 do
    APCDMA1BitAliases[StreamOrder[Index]*APCDMA1AliasStride] := 1;
  CompleteDMA1Start;
  APCTIM3Registers[TIM3DIER] := Requests;
  CompleteDMA1Start;
  APCTIM3Aliases[0] := 1;
end;

end.
