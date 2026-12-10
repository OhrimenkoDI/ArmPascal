unit MikroStrings;
{$mode objfpc}{$H-}{$R-}{$Q-}{$J-}
interface

{ Arrays include the terminator byte. Open array lengths are passed by FPC.
  ABI is private to the translated program, not compatible with MikroE .emcl. }
procedure MikroStringAssignLiteral(var Dest: array of Byte; const Value: ShortString);
procedure MikroStringCopy(var Dest: array of Byte; const Source: array of Byte);
procedure __APCConcatResult(var Dest: array of Byte; const Prefix: ShortString; const Source: array of Byte; const Suffix: ShortString);
procedure __APCAppendResult(var Dest: array of Byte; const Snapshot: array of Byte; const Prefix: ShortString; const Source: array of Byte; const Suffix: ShortString);
procedure __APCTailChar(var Dest: array of Byte; const Prefix: ShortString; Value: Byte; const Suffix: ShortString; Preserve: Boolean);
procedure MikroStringAppendChar(var Dest: array of Byte; Value: Byte);
procedure MikroFloatToStr(Value: System.Single; var Dest: array of Byte);
procedure MikroExtendedToStr(Value: System.Double; var Dest: array of Byte);
procedure MikroByteToHex(Value: Byte; var Dest: array of Byte);
procedure MikroWordToHex(Value: Word; var Dest: array of Byte);
procedure MikroLongIntToHex(Value: System.LongInt; var Dest: array of Byte);
procedure MikroLongWordToHex(Value: LongWord; var Dest: array of Byte);
procedure MikroByteToStr(Value: Byte; var Dest: array of Byte);
procedure MikroIntToStr(Value: System.SmallInt; var Dest: array of Byte);
procedure MikroWordToStr(Value: Word; var Dest: array of Byte);
procedure MikroWordToStrWithZeros(Value: Word; var Dest: array of Byte);
procedure MikroLongWordToStr(Value: LongWord; var Dest: array of Byte);
procedure MikroLtrim(var Dest: array of Byte);
procedure MikroRtrim(var Dest: array of Byte);
function MikroStrToFloat(const Source: array of Byte): System.Single;
function MikroStrToWord(const Source: array of Byte): Word;
function MikroStrToInt(const Source: array of Byte): System.SmallInt;
function MikroHexToByte(const Source: array of Byte): Byte;
function MikroHexToLong(const Source: array of Byte): LongWord;
function MikroStrStr(const Source, Pattern: array of Byte): LongWord; overload;
function MikroStrCmp(const Left, Right: array of Byte): System.SmallInt; overload;
function MikroStrCmp(const Left: array of Byte; const Right: ShortString): System.SmallInt; overload;
function MikroStrCmp(const Left: ShortString; const Right: array of Byte): System.SmallInt; overload;
function __APCStringEqualsLiteral(const Literal: ShortString; const Source: array of Byte): Boolean;
function __APCStringByteEquals(const Source: array of Byte; Index: LongWord; Value: Byte): Boolean; inline;
function MikroStrStr(const Source: array of Byte; const Pattern: ShortString): LongWord; overload;
function MikroStringLength(const Source: array of Byte): LongWord;
function MikroStringLastIndex(const Source: array of Byte): LongWord;

type TMikroConcatPart = record
  Data: PByte;
  Count: LongWord;
end;
function __APCConcatSource(const Source: array of Byte): TMikroConcatPart;
function __APCConcatLiteral(Data: PChar; Count: LongWord): TMikroConcatPart;
procedure __APCConcat(var Dest: array of Byte; const Parts: array of TMikroConcatPart);
procedure __APCAppendLiteral(var Dest: array of Byte; const Suffix: ShortString);
procedure __APCAppendConcat(var Dest: array of Byte; const Parts: array of TMikroConcatPart);
procedure __APCAppendParts(var Dest: array of Byte; const Prefix: ShortString; const Source: array of Byte; const Suffix: ShortString);
procedure __APCConcatAppend(var Dest: array of Byte; const Source: array of Byte; const Suffix: ShortString);
function __APCConcatElement(constref Element: Byte): TMikroConcatPart;
procedure __APCConcatIndexed(var Dest: array of Byte; const Parts: array of TMikroConcatPart);

implementation

{$define APC_GENERAL_DECIMAL}
{$I MikroDecimal.inc}
{$undef APC_GENERAL_DECIMAL}

const
  HexDigits: array[0..15] of Byte = (48,49,50,51,52,53,54,55,56,57,65,66,67,68,69,70);

procedure MikroByteToStr(Value: Byte; var Dest: array of Byte);
var Tens, Hundreds: LongWord;
begin
  if Length(Dest) < 4 then Halt(201);
  { Exact floor(Value/10) for every byte. }
  Tens := (LongWord(Value) * 205) shr 11;
  Hundreds := Tens div 10;
  Dest[0] := 32;
  Dest[1] := 32;
  if Hundreds <> 0 then Dest[0] := 48 + Hundreds;
  if Tens <> 0 then Dest[1] := 48 + Tens - Hundreds * 10;
  Dest[2] := 48 + Value - Tens * 10;
  Dest[3] := 0;
end;

procedure MikroIntToStr(Value: System.SmallInt; var Dest: array of Byte);
var Magnitude, Quotient: LongWord;
    Index: SizeInt;
begin
  if Length(Dest) < 7 then Halt(201);
  for Index := 0 to 4 do Dest[Index] := 32;
  Dest[5] := 48;
  Dest[6] := 0;
  Magnitude := LongWord(Abs(System.LongInt(Value)));
  Index := 5;
  while Magnitude <> 0 do begin
    Quotient := (Magnitude * 52429) shr 19;
    Dest[Index] := 48 + Magnitude - Quotient * 10;
    Magnitude := Quotient;
    Dec(Index);
  end;
  if Value < 0 then Dest[Index] := 45;
end;


procedure MikroWordToStr(Value: Word; var Dest: array of Byte);
var i: SizeInt;
    Product, Quotient: LongWord;
begin
  if Length(Dest) < 6 then Halt(201);
  for i := 0 to 4 do Dest[i] := 32;
  i := 4;
  repeat
    { Exact floor(Value/10) for every 16-bit unsigned Value; product fits 32 bits. }
    Product := LongWord(Value) * 52429;
    Quotient := Product shr 19;
    Dest[i] := 48 + Value - Quotient * 10;
    Value := Quotient;
    Dec(i);
  until Value = 0;
  Dest[5] := 0;
end;

procedure MikroWordToStrWithZeros(Value: Word; var Dest: array of Byte);
var Index: SizeInt;
    Quotient: LongWord;
begin
  if Length(Dest) < 6 then Halt(201);
  for Index := 0 to 4 do Dest[Index] := 48;
  Dest[5] := 0;
  Index := 4;
  while Value <> 0 do begin
    { The 32-bit reciprocal is exact for every Word. }
    Quotient := (LongWord(Value) * 52429) shr 19;
    Dest[Index] := 48 + Value - Quotient * 10;
    Value := Quotient;
    Dec(Index);
  end;
end;

procedure MikroLongWordToStr(Value: LongWord; var Dest: array of Byte);
var Index: SizeInt;
    Quotient: LongWord;
begin
  if Length(Dest) < 11 then Halt(201);
  for Index := 0 to 8 do Dest[Index] := 32;
  Dest[9] := 48;
  Dest[10] := 0;
  Index := 9;
  while Value <> 0 do begin
    Quotient := Value div 10;
    Dest[Index] := 48 + Value - Quotient * 10;
    Value := Quotient;
    Dec(Index);
  end;
end;

procedure MikroLtrim(var Dest: array of Byte);
var Count, First, i: SizeInt;
begin
  Count := MikroStringLength(Dest);
  First := 0;
  while (First < Count) and (Dest[First] = 32) do Inc(First);
  if First = 0 then Exit;
  for i := 0 to Count-First do Dest[i] := Dest[i+First];
end;

procedure MikroRtrim(var Dest: array of Byte);
var Count: SizeInt;
begin
  Count := MikroStringLength(Dest);
  while (Count > 0) and (Dest[Count-1] = 32) do Dec(Count);
  Dest[Count] := 0;
end;

function MikroStrToWord(const Source: array of Byte): Word;
var Count, Digits, i: SizeInt;
    Value: LongInt;
    Digit: Byte;
begin
  Count := MikroStringLength(Source);
  Digits := Count;
  if Count > 5 then begin
    { Only the first five bytes have weight. Legacy divides 65541-Count
      times after its 16-bit counter wraps; nine divisions already yield zero. }
    if Count < 65533 then Exit(0);
    Digits := 5;
  end;
  Value := 0;
  for i := 0 to Digits-1 do begin
    Digit := Source[i];
    Value := Value * 10;
    if Digit <> 32 then Value := Value + Word(LongInt(Digit) - 48);
  end;
  if Count > 5 then
    for i := 1 to 65541-Count do Value := Value div 10;
  Result := Word(Value);
end;

function MikroStrToInt(const Source: array of Byte): System.SmallInt;
var Count, i: SizeInt;
    Value: LongInt;
    Weight, Divisions: Word;
    Digit: Byte;
    Negative: Boolean;
begin
  Count := MikroStringLength(Source);
  { At least nine decimal divisions zero the legacy accumulator for these lengths. }
  if (Count > 6) and (Count < 65533) then Exit(0);
  Value := 0;
  Weight := 10000;
  Negative := False;
  for i := 0 to Count-1 do begin
    Digit := Source[i];
    if Digit = 45 then
      Negative := True
    else if Weight <> 0 then begin
      if Digit <> 32 then Value := Value + Word(LongInt(Digit) - 48) * Weight;
      Weight := Weight div 10;
    end;
  end;
  { The legacy count includes all signs, while the decimal weight skips them. }
  Divisions := Word(5 + Ord(Negative) - Count);
  if Divisions >= 9 then Exit(0);
  for i := 1 to Divisions do Value := Value div 10;
  if Negative then Value := -Value;
  Result := System.SmallInt(Value);
end;

function HexDigit(Code: Byte): LongInt;
begin
  case Code of
    48..57: Result := Code - 48;
    65..70: Result := Code - 55;
    97..102: Result := Code - 87;
  else
    Result := -1;
  end;
end;

function MikroHexToByte(const Source: array of Byte): Byte;
var UpperDigit, LowerDigit: LongInt;
begin
  if Length(Source) < 2 then Halt(201);
  UpperDigit := HexDigit(Source[0]);
  LowerDigit := HexDigit(Source[1]);
  if (UpperDigit < 0) or (LowerDigit < 0) then Exit(0);
  Result := (UpperDigit shl 4) + LowerDigit;
end;

function MikroHexToLong(const Source: array of Byte): LongWord;
var Count, PairCount, i: SizeInt;
    UpperDigit, LowerDigit: LongInt;
begin
  Result := 0;
  Count := MikroStringLength(Source);
  if Count = 0 then Exit;
  for i := 0 to Count-1 do
    if HexDigit(Source[i]) < 0 then Exit;

  { Conversion uses four fixed pairs even when the terminator occurs early. }
  PairCount := Length(Source) div 2;
  if PairCount > 4 then PairCount := 4;
  for i := 0 to PairCount-1 do begin
    UpperDigit := HexDigit(Source[i*2]);
    LowerDigit := HexDigit(Source[i*2+1]);
    if (UpperDigit >= 0) and (LowerDigit >= 0) then
      Result := Result or (LongWord((UpperDigit shl 4) + LowerDigit) shl (24 - 8*i));
  end;
end;

function MikroStrCmp(const Left, Right: array of Byte): System.SmallInt;
var LeftLength, RightLength, Last, i: SizeInt;
begin
  LeftLength := MikroStringLength(Left);
  RightLength := MikroStringLength(Right);
  Last := LeftLength;
  if RightLength < Last then Last := RightLength;
  { Include the first terminator so prefixes return the original byte difference. }
  for i := 0 to Last do begin
    Result := System.SmallInt(Left[i]) - System.SmallInt(Right[i]);
    if Result <> 0 then Exit;
  end;
  Result := 0;
end;

function MikroStrCmp(const Left: array of Byte; const Right: ShortString): System.SmallInt;
var LeftLength, RightLength, Last, Index: SizeInt;
begin
  LeftLength := MikroStringLength(Left);
  RightLength := Length(Right);
  Last := LeftLength;
  if RightLength < Last then Last := RightLength;
  for Index := 0 to Last-1 do begin
    Result := System.SmallInt(Left[Index]) - Ord(Right[Index+1]);
    if Result <> 0 then Exit;
  end;
  if LeftLength > RightLength then Exit(Left[Last]);
  if LeftLength < RightLength then Exit(-Ord(Right[Last+1]));
  Result := 0;
end;

function MikroStrCmp(const Left: ShortString; const Right: array of Byte): System.SmallInt;
begin
  Result := -MikroStrCmp(Right, Left);
end;

function __APCStringEqualsLiteral(const Literal: ShortString; const Source: array of Byte): Boolean;
var Count, Index: SizeInt;
begin
  Count := Length(Literal);
  if Count >= Length(Source) then Exit(False);
  for Index := 0 to Count-1 do
    if Source[Index] <> Ord(Literal[Index+1]) then Exit(False);
  Result := Source[Count] = 0;
end;

function __APCStringByteEquals(const Source: array of Byte; Index: LongWord; Value: Byte): Boolean;
begin
  if Index >= LongWord(Length(Source)) then Exit(False);
  Result := Source[Index] = Value;
end;

function SearchBytes(const Source: array of Byte; Pattern: PByte; PatternLength: SizeInt): LongWord;
var SourceLength, Start, Matched: SizeInt;
begin
  SourceLength := MikroStringLength(Source);
  if (PatternLength > 0) and (PatternLength <= SourceLength) then
    for Start := 0 to SourceLength - PatternLength do begin
      Matched := 0;
      while (Matched < PatternLength) and (Source[Start+Matched] = Pattern[Matched]) do Inc(Matched);
      if Matched = PatternLength then Exit(LongWord(Start));
    end;
  Result := High(LongWord);
end;

function MikroStrStr(const Source, Pattern: array of Byte): LongWord;
var PatternLength: SizeInt;
begin
  PatternLength := MikroStringLength(Pattern);
  Result := SearchBytes(Source, @Pattern[0], PatternLength);
end;

function MikroStrStr(const Source: array of Byte; const Pattern: ShortString): LongWord;
begin
  Result := SearchBytes(Source, @Pattern[1], Length(Pattern));
end;

function __APCConcatSource(const Source: array of Byte): TMikroConcatPart;
begin
  Result.Count := MikroStringLength(Source);
  Result.Data := @Source[0];
end;

function __APCConcatLiteral(Data: PChar; Count: LongWord): TMikroConcatPart;
begin
  { Generated calls pass ASCII string constants, never transient expressions. }
  Result.Data := PByte(Data);
  Result.Count := Count;
end;

procedure __APCConcat(var Dest: array of Byte; const Parts: array of TMikroConcatPart);
var
  Buffer: array[0..255] of Byte;
  Total, Offset, i, j: SizeInt;
begin
  Total := 0;
  for i := 0 to High(Parts) do begin
    if Parts[i].Count > LongWord(255-Total) then Halt(201);
    Total := Total + SizeInt(Parts[i].Count);
  end;
  if Total >= Length(Dest) then Halt(201);
  Offset := 0;
  for i := 0 to High(Parts) do begin
    j := 0;
    while j < SizeInt(Parts[i].Count) do begin
      Buffer[Offset] := Parts[i].Data[j];
      Inc(Offset);
      Inc(j);
    end;
  end;
  Buffer[Total] := 0;
  { Finish all reads before any destination store: direct self-concatenation
    and equal/overlapping buffers cannot corrupt a later input. No heap. }
  for i := 0 to Total do Dest[i] := Buffer[i];
end;

function __APCConcatElement(constref Element: Byte): TMikroConcatPart;
begin
  Result.Count := 1;
  if Element = 0 then Result.Data := nil
  else Result.Data := @Element;
end;

procedure __APCConcatIndexed(var Dest: array of Byte; const Parts: array of TMikroConcatPart);
var i: SizeInt;
begin
  for i := 0 to High(Parts) do
    if (Parts[i].Data = nil) and (Parts[i].Count = 1) then begin
      __APCConcat(Dest, Slice(Parts, i));
      Exit;
    end;
  __APCConcat(Dest, Parts);
end;

procedure __APCAppendLiteral(var Dest: array of Byte; const Suffix: ShortString);
var Start, Count, Index: SizeInt;
begin
  Start := MikroStringLength(Dest);
  Count := Length(Suffix);
  if Start + Count >= Length(Dest) then Halt(201);
  for Index := 1 to Count do Dest[Start+Index-1] := Ord(Suffix[Index]);
  Dest[Start+Count] := 0;
end;

procedure __APCAppendConcat(var Dest: array of Byte; const Parts: array of TMikroConcatPart);
var
  Fragment: array[0..255] of Byte;
  Offset, Count: SizeInt;
begin
  Offset := MikroStringLength(Dest);
  __APCConcat(Fragment, Parts);
  Count := MikroStringLength(Fragment);
  if Offset + Count >= Length(Dest) then Halt(201);
  Move(Fragment[0], Dest[Offset], Count+1);
end;

procedure __APCAppendParts(var Dest: array of Byte; const Prefix: ShortString; const Source: array of Byte; const Suffix: ShortString);
var Start, LeftSize, SourceSize, RightSize, Total: SizeInt;
begin
  Start := MikroStringLength(Dest);
  LeftSize := Length(Prefix);
  SourceSize := MikroStringLength(Source);
  RightSize := Length(Suffix);
  Total := Start + LeftSize + SourceSize + RightSize;
  if Total >= Length(Dest) then Halt(201);
  { Read the variable source before any literal stores, even when it overlaps Dest. }
  if SourceSize <> 0 then Move(Source[0], Dest[Start+LeftSize], SourceSize);
  if LeftSize <> 0 then Move(Prefix[1], Dest[Start], LeftSize);
  if RightSize <> 0 then Move(Suffix[1], Dest[Start+LeftSize+SourceSize], RightSize);
  Dest[Total] := 0;
end;

procedure __APCConcatAppend(var Dest: array of Byte; const Source: array of Byte; const Suffix: ShortString);
var PrefixLength, SourceLength, SuffixLength, Total: SizeInt;
begin
  PrefixLength := MikroStringLength(Dest);
  SourceLength := MikroStringLength(Source);
  SuffixLength := Length(Suffix);
  Total := PrefixLength + SourceLength + SuffixLength;
  if (Total > 255) or (Total >= Length(Dest)) then Halt(201);
  { The prefix is already in place. Move preserves overlapping string inputs. }
  if SourceLength <> 0 then Move(Source[0], Dest[PrefixLength], SourceLength);
  if SuffixLength <> 0 then Move(Suffix[1], Dest[PrefixLength + SourceLength], SuffixLength);
  Dest[Total] := 0;
end;

procedure CopyResultParts(var Dest: array of Byte; const Snapshot: array of Byte;
  const Prefix: ShortString; const Source: array of Byte; const Suffix: ShortString);
var Preserved, LeftSize, RightSize, SourceSize, Index: SizeInt;
begin
  Preserved := 0;
  if Length(Snapshot) <> 0 then Preserved := MikroStringLength(Snapshot);
  LeftSize := Length(Prefix);
  RightSize := Length(Suffix);
  SourceSize := MikroStringLength(Source);
  if Preserved + LeftSize + SourceSize + RightSize >= Length(Dest) then Halt(201);
  for Index := 0 to Preserved-1 do Dest[Index] := Snapshot[Index];
  for Index := 1 to LeftSize do Dest[Preserved+Index-1] := Ord(Prefix[Index]);
  Inc(LeftSize, Preserved);
  for Index := 0 to SourceSize-1 do Dest[LeftSize+Index] := Source[Index];
  Inc(LeftSize, SourceSize);
  for Index := 1 to RightSize do Dest[LeftSize+Index-1] := Ord(Suffix[Index]);
  Dest[LeftSize+RightSize] := 0;
end;

procedure __APCConcatResult(var Dest: array of Byte; const Prefix: ShortString; const Source: array of Byte; const Suffix: ShortString);
begin
  CopyResultParts(Dest, [], Prefix, Source, Suffix);
end;

procedure __APCAppendResult(var Dest: array of Byte; const Snapshot: array of Byte; const Prefix: ShortString; const Source: array of Byte; const Suffix: ShortString);
begin
  CopyResultParts(Dest, Snapshot, Prefix, Source, Suffix);
end;

procedure __APCTailChar(var Dest: array of Byte; const Prefix: ShortString; Value: Byte; const Suffix: ShortString; Preserve: Boolean);
var Start, Count, Tail, Index: SizeInt;
begin
  Start := 0;
  if Preserve then Start := MikroStringLength(Dest);
  Count := Length(Prefix);
  Tail := Length(Suffix);
  if Preserve and (Value = 0) then begin
    if Start + Count >= Length(Dest) then Halt(201);
  end else if Start + Count + Tail + 1 >= Length(Dest) then Halt(201);
  for Index := 1 to Count do Dest[Start+Index-1] := Ord(Prefix[Index]);
  Inc(Start, Count);
  Dest[Start] := Value;
  if Preserve and (Value = 0) then Exit;
  for Index := 1 to Tail do Dest[Start+Index] := Ord(Suffix[Index]);
  Dest[Start+Tail+1] := 0;
end;


procedure MikroStringAppendChar(var Dest: array of Byte; Value: Byte);
var Offset: SizeInt;
begin
  if Value = 0 then Exit;
  Offset := MikroStringLength(Dest);
  if Offset + 1 >= Length(Dest) then Halt(201);
  Dest[Offset] := Value;
  Dest[Offset+1] := 0;
end;

function MikroStringLastIndex(const Source: array of Byte): LongWord;
begin
  { Narrow before returning: the legacy Length-1 expression is unsigned 32-bit,
    including $FFFFFFFF for empty strings. It is not a signed negative bound. }
  Result := LongWord(MikroStringLength(Source) - 1);
end;

function MikroStringLength(const Source: array of Byte): LongWord;
var i: SizeInt;
begin
  for i := 0 to High(Source) do
    if Source[i] = 0 then begin
      Result := i;
      Exit;
    end;
  Halt(201);
  Result := 0;
end;

procedure MikroStringAssignLiteral(var Dest: array of Byte; const Value: ShortString);
var i, Count: SizeInt;
begin
  Count := Length(Value);
  if Count >= Length(Dest) then Halt(201);
  for i := 0 to Count-1 do Dest[i] := Ord(Value[i+1]);
  Dest[Count] := 0;
end;

procedure MikroStringCopy(var Dest: array of Byte; const Source: array of Byte);
var i, Count: SizeInt;
begin
  Count := 0;
  while (Count < Length(Source)) do begin
    if Source[Count] = 0 then Break;
    Inc(Count);
  end;
  { Validate the entire write before changing destination memory. }
  if (Count >= Length(Source)) or (Count >= Length(Dest)) then Halt(201);
  for i := 0 to Count do Dest[i] := Source[i];
end;

procedure MikroByteToHex(Value: Byte; var Dest: array of Byte);
begin
  if Length(Dest) < 3 then Halt(201);
  Dest[0] := HexDigits[Value shr 4];
  Dest[1] := HexDigits[Value and $F];
  Dest[2] := 0;
end;

procedure MikroWordToHex(Value: Word; var Dest: array of Byte);
begin
  if Length(Dest) < 5 then Halt(201);
  Dest[0] := HexDigits[Value shr 12];
  Dest[1] := HexDigits[(Value shr 8) and $F];
  Dest[2] := HexDigits[(Value shr 4) and $F];
  Dest[3] := HexDigits[Value and $F];
  Dest[4] := 0;
end;

procedure MikroLongWordToHex(Value: LongWord; var Dest: array of Byte);
var Digits: PByte;
begin
  { Check before any store, including the terminating zero. }
  if Length(Dest) < 9 then Halt(201);
  Digits := @HexDigits[0];
  Dest[0] := Digits[Value shr 28];
  Dest[1] := Digits[(Value shr 24) and $F];
  Dest[2] := Digits[(Value shr 20) and $F];
  Dest[3] := Digits[(Value shr 16) and $F];
  Dest[4] := Digits[(Value shr 12) and $F];
  Dest[5] := Digits[(Value shr 8) and $F];
  Dest[6] := Digits[(Value shr 4) and $F];
  Dest[7] := Digits[Value and $F];
  Dest[8] := 0;
end;

procedure MikroLongIntToHex(Value: System.LongInt; var Dest: array of Byte);
begin
  { Preserve the signed value's 32-bit representation, including MinLongInt.
    The shared formatter validates destination capacity before its first store. }
  MikroLongWordToHex(System.LongWord(Value), Dest);
end;

procedure MikroExtendedToStr(Value: System.Double; var Dest: array of Byte);
const
  FractionMask = QWord($000FFFFFFFFFFFFF);
  IntegerBit = QWord($0010000000000000);
  FixedMask = QWord($00FFFFFFFFFFFFFF);
var
  Bits: record case Byte of 0: (Number: System.Double); 1: (Raw: QWord); end;
  Fixed: QWord;
  BinaryExponent, DecimalExponent, Point, Used, Last, Index: LongInt;
  AbsoluteExponent: LongWord;
  Negative, Scientific: Boolean;
  Digits: array[0..15] of Byte;
  Buffer: array[0..23] of Byte;

  procedure Put(Octet: Byte); inline;
  begin
    Buffer[Used] := Octet;
    Inc(Used);
  end;

begin
  Bits.Number := Value;
  Negative := (Bits.Raw shr 63) <> 0;
  Bits.Raw := Bits.Raw and QWord($7FFFFFFFFFFFFFFF);
  Used := 0;
  if Bits.Raw = 0 then Put(48)
  else if (Bits.Raw shr 52) = $7FF then begin
    if (Bits.Raw and FractionMask) <> 0 then begin
      Put(78); Put(97); Put(78);
    end else begin
      if Negative then Put(45);
      Put(73); Put(78); Put(70);
    end;
  end else begin
    DecimalExponent := 0;
    if (Bits.Raw shr 52) = 0 then begin
      { Form an exact fraction first. Multiplication need not consume a
        binary64 subnormal even when the caller enables flush-to-zero. }
      BinaryExponent := 1023;
      while (Bits.Raw and IntegerBit) = 0 do begin
        Bits.Raw := Bits.Raw shl 1;
        Dec(BinaryExponent);
      end;
      Bits.Raw := (Bits.Raw and FractionMask) or (QWord(BinaryExponent) shl 52);
      Bits.Number := Bits.Number * 2.2250738585072014;
      DecimalExponent := -308;
    end;
    while Bits.Number < 1.0 do begin
      Bits.Number := Bits.Number * 10.0;
      Dec(DecimalExponent);
    end;
    while Bits.Number >= 10.0 do begin
      Bits.Number := Bits.Number * 0.1;
      Inc(DecimalExponent);
    end;

    { Use the normalized binary mantissa for decimal digits. The 56-bit
      fractional remainder and its product by ten always fit in QWord. }
    Fixed := ((Bits.Raw and FractionMask) or IntegerBit) shl
      (LongInt(Bits.Raw shr 52) - 1019);
    for Index := 0 to High(Digits) do begin
      Digits[Index] := 48 + (Fixed shr 56);
      Fixed := (Fixed and FixedMask) * 10;
    end;
    Last := High(Digits);
    while (Last > 0) and (Digits[Last] = 48) do Dec(Last);
    Scientific := (DecimalExponent < 0) or (DecimalExponent > 6);
    Point := 1;
    if not Scientific then Point := DecimalExponent + 1;
    if Last < Point - 1 then Last := Point - 1;

    if Negative then Put(45);
    for Index := 0 to Last do begin
      if Index = Point then Put(46);
      Put(Digits[Index]);
    end;
    if Scientific then begin
      Put(101);
      if DecimalExponent < 0 then begin
        Put(45);
        AbsoluteExponent := LongWord(-DecimalExponent);
      end else AbsoluteExponent := LongWord(DecimalExponent);
      if AbsoluteExponent >= 100 then Put(48 + AbsoluteExponent div 100);
      if AbsoluteExponent >= 10 then Put(48 + (AbsoluteExponent div 10) mod 10);
      Put(48 + AbsoluteExponent mod 10);
    end;
  end;
  if Used >= Length(Dest) then Halt(202);
  Buffer[Used] := 0;
  for Index := 0 to Used do Dest[Index] := Buffer[Index];
end;


procedure MikroFloatToStr(Value: System.Single; var Dest: array of Byte);
var
  Bits: record case Byte of 0: (Float: System.Single); 1: (Raw: LongWord); end;
  Magnitude, Mantissa, Whole, Remainder, Fraction, Divisor, Quotient: LongWord;
  Wide: record case Byte of 0: (Value: QWord); 1: (LowWord, HighWord: LongWord); end;
  Top, Mask, Half, Tail: QWord;
  Shift, Discard, Count, Cursor, i: LongInt;
  Negative: Boolean;
  Digits: array[0..9] of Byte;
begin
  Bits.Float := Value;
  Magnitude := Bits.Raw and $7FFFFFFF;
  { Native overflow/NaN/Inf formatting is inconsistent across CPUs.
    Reject before touching the destination, rather than fabricate a number. }
  if Magnitude >= $4F000000 then Halt(202);
  Negative := ((Bits.Raw and $80000000) <> 0) and (Magnitude <> 0);
  Mantissa := Magnitude and $7FFFFF;
  if (Magnitude shr 23) = 0 then Shift := 149
  else begin
    Mantissa := Mantissa or $800000;
    Shift := 150 - LongInt(Magnitude shr 23);
  end;
  if Shift <= 0 then begin Whole := Mantissa shl (-Shift); Remainder := 0; end
  else if Shift < 24 then begin
    Whole := Mantissa shr Shift;
    Remainder := Mantissa and ((LongWord(1) shl Shift) - 1);
  end else begin Whole := 0; Remainder := Mantissa; end;
  Fraction := 0;
  if (Shift > 0) and (Shift < 64) then begin
    Wide.Value := QWord(Remainder) * 100000;
    {$ifdef CPUARMV6M}
    { Native M0 software multiplication rounds the scaled fraction to binary32.
      Recreate nearest-even using integers; do not change global SOFT rounding. }
    Top := Wide.Value; Discard := 0;
    while Top > $FFFFFF do begin Top := Top shr 1; Inc(Discard); end;
    if Discard > 0 then begin
      Mask := (QWord(1) shl Discard) - 1;
      Half := QWord(1) shl (Discard - 1);
      Tail := Wide.Value and Mask;
      if (Tail > Half) or ((Tail = Half) and ((Top and 1) <> 0)) then Inc(Top);
      Wide.Value := Top shl Discard;
    end;
    {$endif}
    { Native M4/M7 startup selects toward-zero. Integer truncation of the exact
      scaled fraction gives the same integer, without relying on an FPU. }
    {$ifdef CPUARMV6M}
    Fraction := LongWord(Wide.Value shr Shift);
    {$else}
    { Split at the 32-bit boundary so the ARM backend emits native shifts. }
    if Shift < 32 then
      Fraction := (Wide.LowWord shr Shift) or (Wide.HighWord shl (32 - Shift))
    else
      Fraction := Wide.HighWord shr (Shift - 32);
    {$endif}
  end;
  Count := 0;
  repeat
    Quotient := Whole div 10;
    Digits[Count] := 48 + (Whole - Quotient * 10);
    Whole := Quotient;
    Inc(Count);
  until Whole = 0;
  Cursor := Ord(Negative);
  { Check space for the whole digits, decimal point, five fractional
    digits and final NUL before the first destination store. }
  if Length(Dest) <= Cursor+Count+6 then Halt(201);
  if Negative then Dest[0] := 45;
  while Count > 0 do begin Dec(Count); Dest[Cursor] := Digits[Count]; Inc(Cursor); end;
  Dest[Cursor] := 46; Inc(Cursor);
  Divisor := 10000;
  for i := 0 to 4 do begin
    Quotient := Fraction div Divisor;
    Dest[Cursor] := 48 + Quotient; Inc(Cursor);
    Fraction := Fraction - Quotient * Divisor;
    Divisor := Divisor div 10;
  end;
  Dest[Cursor] := 0;
end;

end.
