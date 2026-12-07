unit MikroStrings;
{$mode objfpc}{$H-}{$R-}{$Q-}{$J-}
interface

{ Arrays include the terminator byte. Open array lengths are passed by FPC.
  ABI is private to the translated program, not compatible with MikroE .emcl. }
procedure MikroStringAssignLiteral(var Dest: array of Byte; const Value: ShortString);
procedure MikroStringCopy(var Dest: array of Byte; const Source: array of Byte);
procedure MikroLongIntToHex(Value: System.LongInt; var Dest: array of Byte);
procedure MikroLongWordToHex(Value: LongWord; var Dest: array of Byte);
procedure MikroWordToStr(Value: Word; var Dest: array of Byte);
procedure MikroLtrim(var Dest: array of Byte);
function MikroStringLength(const Source: array of Byte): LongWord;
function MikroStringLastIndex(const Source: array of Byte): LongWord;

type TMikroConcatPart = record
  Data: PByte;
  Count: LongWord;
end;
function __APCConcatSource(const Source: array of Byte): TMikroConcatPart;
function __APCConcatLiteral(Data: PChar; Count: LongWord): TMikroConcatPart;
procedure __APCConcat(var Dest: array of Byte; const Parts: array of TMikroConcatPart);

implementation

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

procedure MikroLtrim(var Dest: array of Byte);
var Count, First, i: SizeInt;
begin
  Count := MikroStringLength(Dest);
  First := 0;
  while (First < Count) and (Dest[First] = 32) do Inc(First);
  if First = 0 then Exit;
  for i := 0 to Count-First do Dest[i] := Dest[i+First];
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

procedure MikroLongWordToHex(Value: LongWord; var Dest: array of Byte);
const
  Digits: array[0..15] of Byte = (48,49,50,51,52,53,54,55,56,57,65,66,67,68,69,70);
begin
  { Check before any store, including the terminating zero. }
  if Length(Dest) < 9 then Halt(201);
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

end.
