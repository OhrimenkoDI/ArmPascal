unit MikroIntegerSqrtF401;
{$mode objfpc}{$H-}{$B-}{$R-}{$Q-}
{$if not (defined(FPC_MCU_STM32F401CC) or defined(FPC_MCU_STM32F401RC) or defined(FPC_MCU_STM32F401RE))}
  {$fatal MikroIntegerSqrtF401 requires an STM32F401CC/RC/RE target}
{$endif}

interface

function MikroSqrtInt16(Value: Single): SmallInt;

implementation

function MikroSqrtInt16(Value: Single): SmallInt;
var Bits, Exponent, Steps, Root, Remainder, Trial, Carry: LongWord;
begin
  Move(Value, Bits, SizeOf(Bits));
  Exponent := (Bits shr 23) and $FF;
  if (Bits and $80000000 <> 0) or (Exponent < 127) or (Exponent = $FF) then Exit(0);
  { sqrt(2^62) exceeds signed 32-bit range. Conversion saturates at MaxInt32,
    whose low halfword interpreted as an Integer is -1. }
  if Exponent >= 189 then Exit(-1);

  { Feed only the integer bits in descending pairs. The leading 1 is the
    first bit of a pair for odd unbiased exponents, the second for even. }
  Exponent := Exponent-127;
  Steps := (Exponent shr 1)+1;
  Bits := ((Bits and $7FFFFF) or $800000) shl (7+(Exponent and 1));
  Root := 0;
  Remainder := 0;
  repeat
    Trial := (Root shl 2) or 1;
    Carry := Remainder shr 30;
    Remainder := (Remainder shl 2) or (Bits shr 30);
    Bits := Bits shl 2;
    Root := Root shl 1;
    { The shifted remainder may have one extra bit. On that path the
      trial always fits, and subtraction leaves a 32-bit remainder. }
    if (Carry <> 0) or (Remainder >= Trial) then begin
      Dec(Remainder, Trial);
      Inc(Root);
    end;
    Dec(Steps);
  until Steps = 0;
  Result := SmallInt(Root);
end;

end.
