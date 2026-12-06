unit MikroStrings;
{$mode objfpc}{$H-}{$R-}{$Q-}
interface

{ Arrays include the terminator byte. Open array lengths are passed by FPC.
  ABI is private to the translated program, not compatible with MikroE .emcl. }
procedure MikroStringAssignLiteral(var Dest: array of Byte; const Value: ShortString);
procedure MikroStringCopy(var Dest: array of Byte; const Source: array of Byte);
procedure MikroLongWordToHex(Value: LongWord; var Dest: array of Byte);

implementation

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
var i: LongInt; Digit: Byte;
begin
  if Length(Dest) < 9 then Halt(201);
  for i := 0 to 7 do begin
    Digit := Byte((Value shr ((7-i)*4)) and $F);
    if Digit < 10 then Dest[i] := 48+Digit else Dest[i] := 55+Digit;
  end;
  Dest[8] := 0;
end;

end.
