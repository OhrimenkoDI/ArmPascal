unit MikroIntegerSqrtF401;
{$mode objfpc}{$H-}{$B-}{$R-}{$Q-}
{$if not (defined(FPC_MCU_STM32F401CC) or defined(FPC_MCU_STM32F401RC) or defined(FPC_MCU_STM32F401RE))}
  {$fatal MikroIntegerSqrtF401 requires an STM32F401CC/RC/RE target}
{$endif}

interface

function MikroSqrtInt16(Value: Single): SmallInt;

implementation

function MikroSqrtInt16(Value: Single): SmallInt;
var Bits, Exponent, Fraction: LongWord;
    Remaining, Root, Digit: QWord;
begin
  Move(Value, Bits, SizeOf(Bits));
  Exponent := (Bits shr 23) and $FF;
  Fraction := Bits and $7FFFFF;
  if (Bits and $80000000 <> 0) or (Exponent < 127) or (Exponent = $FF) then Exit(0);
  { sqrt(2^62) exceeds signed 32-bit range. Conversion saturates at MaxInt32,
    whose low halfword interpreted as an Integer is -1. }
  if Exponent >= 189 then Exit(-1);

  { floor(sqrt(x)) = floor(sqrt(floor(x))) for nonnegative x. }
  Remaining := Fraction or $800000;
  if Exponent < 150 then Remaining := Remaining shr (150-Exponent)
  else Remaining := Remaining shl (Exponent-150);
  Root := 0;
  Digit := QWord(1) shl 60;
  while Digit > Remaining do Digit := Digit shr 2;
  while Digit <> 0 do begin
    if Remaining >= Root+Digit then begin
      Dec(Remaining, Root+Digit);
      Root := (Root shr 1)+Digit;
    end else
      Root := Root shr 1;
    Digit := Digit shr 2;
  end;
  Result := SmallInt(Root);
end;

end.
