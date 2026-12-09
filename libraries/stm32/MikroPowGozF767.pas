unit MikroPowGozF767;
{$mode objfpc}{$H-}{$B-}
{$if not defined(FPC_MCU_STM32F767ZI)}
  {$fatal MikroPowGozF767 requires STM32F767ZI}
{$endif}

interface

function Pow(Base, Exponent: Single): Single;

implementation

function Pow(Base, Exponent: Single): Single;
var NegativeResult: Boolean;
    WholeExponent: LongInt;
    Logarithm, Product: Single;
begin
  if Exponent = 0 then Exit(1);
  if Base = 0 then Exit(0);
  NegativeResult := False;
  if Base < 0 then begin
    if not ((Exponent >= -2147483648.0) and (Exponent < 2147483648.0)) then Exit(0);
    WholeExponent := Trunc(Exponent);
    if Single(WholeExponent) <> Exponent then Exit(0);
    NegativeResult := Odd(WholeExponent);
    Base := -Base;
  end;
  Logarithm := Ln(Base);
  Product := Logarithm * Exponent;
  Result := Exp(Product);
  if NegativeResult then Result := -Result;
end;

end.
