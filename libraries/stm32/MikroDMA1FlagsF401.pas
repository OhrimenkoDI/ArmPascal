unit MikroDMA1FlagsF401;
{$mode objfpc}{$H-}{$B-}
{$if not (defined(FPC_MCU_STM32F401CC) or defined(FPC_MCU_STM32F401RC) or defined(FPC_MCU_STM32F401RE))}
  {$fatal MikroDMA1FlagsF401 requires an STM32F401CC/RC/RE target}
{$endif}

interface

var
  { Numeric absolute references are volatile in the pinned ARM compiler. }
  APCDMA1StatusRegisters: array[0..1] of LongWord absolute $40026000;
  APCDMA1ClearRegisters: array[0..1] of LongWord absolute $40026008;

function APCDMA1TestFlag(HighRegister, BitIndex: LongWord): Boolean;
procedure APCDMA1ClearFlag(HighRegister, BitIndex, Value: LongWord);

implementation

const
  ValidFlags = $0F7D0F7D;

function FlagMask(HighRegister, BitIndex: LongWord): LongWord;
begin
  if (HighRegister > 1) or (BitIndex > 31) then Halt(212);
  Result := LongWord(1) shl BitIndex;
  if (Result and ValidFlags) = 0 then Halt(212);
end;

function APCDMA1TestFlag(HighRegister, BitIndex: LongWord): Boolean;
var Mask: LongWord;
begin
  Mask := FlagMask(HighRegister, BitIndex);
  Result := (APCDMA1StatusRegisters[HighRegister] and Mask) <> 0;
end;

procedure APCDMA1ClearFlag(HighRegister, BitIndex, Value: LongWord);
var Mask: LongWord;
begin
  Mask := FlagMask(HighRegister, BitIndex);
  case Value of
    0: ;
    1: APCDMA1ClearRegisters[HighRegister] := Mask;
  else
    Halt(212);
  end;
end;

end.
