unit MikroDMA1StartF401;
{$mode objfpc}{$H-}{$B-}
{$if not (defined(FPC_MCU_STM32F401CC) or defined(FPC_MCU_STM32F401RC) or defined(FPC_MCU_STM32F401RE))}
  {$fatal MikroDMA1StartF401 requires an STM32F401CC/RC/RE target}
{$endif}

interface

procedure APCStartTimer3DMA1(Buffer1, Buffer2, Buffer3, Buffer4: Pointer; Count: LongWord);

implementation

uses MikroDMA1BuffersF401;

const
  TIM3CR1 = $40000400;
  TIM3CR2 = $40000404;
  TIM3DIER = $4000040C;
  CCMask = $1E00;
  CCR1 = $40000434;
  DMA1StatusLow = $40026000;
  DMA1StatusHigh = $40026004;
  DMA1ClearLow = $40026008;
  DMA1ClearHigh = $4002600C;
  StreamControl: array[0..3] of LongWord = ($40026070, $40026088, $400260B8, $40026040);
  StreamConfig = $0A002D40;  { Channel 5, circular incrementing halfwords to peripheral. }
  Stream4HalfTransfer = $08;
  LowErrors = $0D shl 16;
  HighErrors = $0D or ($0D shl 6) or ($0D shl 22);
  LowFlags = $3D shl 16;
  HighFlags = $3D or ($3D shl 6) or ($3D shl 22);

function LoadRegister(Address: LongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

procedure StoreRegister(Address, Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

procedure CompleteDMA1Start; assembler; nostackframe;
asm
  dsb
end;

procedure Enable(Address: LongWord);
begin
  StoreRegister($42000000+(Address-$40000000)*32, 1);
end;

procedure APCStartTimer3DMA1(Buffer1, Buffer2, Buffer3, Buffer4: Pointer; Count: LongWord);
var Buffers: array[0..3] of LongWord;
    Index, Control, Required, Requests: LongWord;
begin
  if (Count = 0) or (Count > $FFFF) then Halt(217);
  Buffers[0] := PtrUInt(Buffer1);
  Buffers[1] := PtrUInt(Buffer2);
  Buffers[2] := PtrUInt(Buffer3);
  Buffers[3] := PtrUInt(Buffer4);
  for Index := 0 to 3 do
    if not APCValidDMA1WordRange(Buffers[Index], 2*Count) then Halt(217);

  { Keep the counter stopped and validate every stream before any mutation. }
  if LoadRegister(TIM3CR1) and $07 <> $04 then Halt(217); { CEN/UDIS clear, URS set. }
  if LoadRegister(TIM3CR2) and $08 = 0 then Halt(217);    { CCDS set. }
  Requests := LoadRegister(TIM3DIER);
  if Requests and CCMask <> CCMask then Halt(217);
  for Index := 0 to 3 do begin
    Control := StreamControl[Index];
    Required := StreamConfig;
    if Index = 0 then Required := Required or Stream4HalfTransfer;
    if LoadRegister(Control) <> Required then Halt(217);
    if LoadRegister(Control+$14) and $84 <> 0 then Halt(217); { Direct mode and no FIFO error IRQ. }
    if LoadRegister(Control+$08) <> CCR1+4*Index then Halt(217);
    if LoadRegister(Control+$0C) <> Buffers[Index] then Halt(217);
  end;
  if LoadRegister(DMA1StatusLow) and LowErrors <> 0 then Halt(217);
  if LoadRegister(DMA1StatusHigh) and HighErrors <> 0 then Halt(217);

  StoreRegister(TIM3DIER, Requests and not CCMask);
  for Index := 0 to 3 do
    StoreRegister(StreamControl[Index]+$04, Count);
  StoreRegister(DMA1ClearLow, LowFlags);
  StoreRegister(DMA1ClearHigh, HighFlags);
  CompleteDMA1Start;
  for Index := 0 to 3 do
    Enable(StreamControl[Index]);
  CompleteDMA1Start;
  StoreRegister(TIM3DIER, Requests);
  CompleteDMA1Start;
  Enable(TIM3CR1);
end;

end.
