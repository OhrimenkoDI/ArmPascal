unit MikroGozWindowIOF767;
{$mode objfpc}{$H-}{$B-}
{$if not defined(FPC_MCU_STM32F767ZI)}
  {$fatal MikroGozWindowIOF767 requires STM32F767ZI}
{$endif}

interface

procedure APCSampleWindowInputs;
procedure APCDriveWindowOutputs;

implementation

const
  InputWord = $2000F004;
  OutputWord = $2000F014;
  WindowState = $2000F034;
  WindowControl = $2000F038;
  GpioInput = $40020010;
  GpioOutput = $40020014;

  { High nibble is GPIO bank A=0; low nibble is the pin. }
  InputPins: array[0..15] of Byte = (
    $6A,$6F,$46,$61,$59,$58,$52,$45,
    $44,$42,$63,$62,$33,$20,$10,$04);
  OutputPins: array[0..13] of Byte = (
    $19,$18,$06,$05,$1A,$13,$3B,$03,
    $4C,$4A,$4F,$4E,$6E,$64);

function LoadHalf(Address: LongWord): LongWord; assembler; nostackframe;
asm
  ldrh r0, [r0]
end;

procedure StoreHalf(Address, Value: LongWord); assembler; nostackframe;
asm
  strh r1, [r0]
end;

procedure WriteBit(Address, Index, Value: LongWord);
var Prior, Mask: LongWord;
begin
  Prior := Read32(Address);
  Mask := LongWord(1) shl Index;
  Write32(Address, (Prior and not Mask) or ((Value and 1) shl Index));
end;

procedure APCSampleWindowInputs;
var Index, Pin, Value: LongWord;
begin
  for Index := 0 to High(InputPins) do begin
    Pin := InputPins[Index];
    Value := Read32(GpioInput + ((Pin and $F0) shl 6)) shr (Pin and $F);
    WriteBit(InputWord, Index, Value);
  end;
  for Index := 0 to 15 do begin
    Value := LoadHalf(WindowControl) shr Index;
    WriteBit(InputWord, Index + 16, Value);
  end;
end;

procedure APCDriveWindowOutputs;
var Index, Pin, Value, Prior, Mask: LongWord;
begin
  for Index := 0 to High(OutputPins) do begin
    Pin := OutputPins[Index];
    Value := Read32(OutputWord) shr Index;
    WriteBit(GpioOutput + ((Pin and $F0) shl 6), Pin and $F, Value);
  end;
  for Index := 0 to 15 do begin
    Value := (Read32(OutputWord) shr (Index + 16)) and 1;
    Prior := LoadHalf(WindowState);
    Mask := LongWord(1) shl Index;
    StoreHalf(WindowState, (Prior and not Mask) or (Value shl Index));
  end;
end;

end.
