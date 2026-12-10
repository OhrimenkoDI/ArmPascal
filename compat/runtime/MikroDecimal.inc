const
  DecimalPower: array[0..9] of System.Single = (
    1.0, 10.0, 100.0, 1000.0, 10000.0, 100000.0, 1000000.0,
    10000000.0, 100000000.0, 1000000000.0
  );

{$ifdef APC_GENERAL_DECIMAL}
function MikroStrToFloat(const Source: array of Byte): System.Single;
{$else}
function ParseDecimal(const Source: array of Byte): System.Single;
{$endif}
var
  Index, Count, FirstDigit, PointIndex: SizeInt;
  Code: Byte;
  {$ifdef APC_GENERAL_DECIMAL} Negative: Boolean; {$endif}
  Digit, Contribution: System.Single;
begin
  Result := 0.0;
  Count := 0;
  FirstDigit := 0;
  PointIndex := -1;
  {$ifdef APC_GENERAL_DECIMAL} Negative := False; {$endif}
  while Count <= High(Source) do begin
    Code := Source[Count];
    if Code = 0 then Break;
    if Count = 20 then Exit;
    case Code of
      {$ifdef APC_GENERAL_DECIMAL} 43, {$endif} 45: begin
        if Count <> 0 then Exit;
        FirstDigit := 1;
        {$ifdef APC_GENERAL_DECIMAL} Negative := Code = 45; {$endif}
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
  {$ifdef APC_GENERAL_DECIMAL}
  if (Count > High(Source)) or (Count = FirstDigit) then Exit;
  if PointIndex < 0 then PointIndex := Count
  else if (PointIndex = FirstDigit) and (Count = PointIndex+1) then Exit;
  if (PointIndex-FirstDigit > 9) or (Count-PointIndex > 10) then Exit;
  {$else}
  if (Count > High(Source)) or (PointIndex < 1) or (PointIndex > 9) or
     (Count-PointIndex > 10) then Exit;
  {$endif}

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
  {$ifdef APC_GENERAL_DECIMAL}
  if Negative then Result := -Result;
  {$else}
  if FirstDigit <> 0 then Result := -Result;
  {$endif}
end;
