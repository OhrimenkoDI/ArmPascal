unit APCGozWindowReal;
{$mode objfpc}{$H-}{$R-}{$Q-}

interface

function ParseDecimal(const Source: array of Byte): System.Single;

implementation

const
  DecimalPower: array[0..9] of System.Single = (
    1.0, 10.0, 100.0, 1000.0, 10000.0, 100000.0, 1000000.0,
    10000000.0, 100000000.0, 1000000000.0
  );

function ParseDecimal(const Source: array of Byte): System.Single;
var
  Index, Count, FirstDigit, PointIndex: SizeInt;
  Code: Byte;
  Digit, Contribution: System.Single;
begin
  Result := 0.0;
  Count := 0;
  FirstDigit := 0;
  PointIndex := -1;
  while Count <= High(Source) do begin
    Code := Source[Count];
    if Code = 0 then Break;
    if Count = 20 then Exit;
    case Code of
      45: begin
        if Count <> 0 then Exit;
        FirstDigit := 1;
      end;
      46: begin
        if PointIndex >= 0 then Exit;
        PointIndex := Count;
      end;
      48..57: ;
    else
      Exit;
    end;
    Inc(Count);
  end;
  if (Count > High(Source)) or (PointIndex < 1) or (PointIndex > 9) or
     (Count-PointIndex > 10) then Exit;

  { All weights are exact in binary32. Preserve the native multiply/divide
    followed by addition for each digit in input order. }
  for Index := FirstDigit to PointIndex-1 do begin
    Digit := System.LongInt(Source[Index])-48;
    Contribution := Digit*DecimalPower[PointIndex-Index-1];
    Result := Result+Contribution;
  end;
  for Index := PointIndex+1 to Count-1 do begin
    Digit := System.LongInt(Source[Index])-48;
    Contribution := Digit/DecimalPower[Index-PointIndex];
    Result := Result+Contribution;
  end;
  if FirstDigit <> 0 then Result := -Result;
end;

end.
