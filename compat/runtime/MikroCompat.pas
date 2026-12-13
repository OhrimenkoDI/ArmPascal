unit MikroCompat;
{$mode objfpc}{$H-}{$R-}{$Q-}
interface

{ Legacy memcpy is a procedure with a 16-bit count and forward byte copying. }
procedure MikroMemcpy(Destination, Source: Pointer; Count: Word);

{ Legacy memset writes Count bytes in ascending address order. }
procedure MikroMemSet(Destination: Pointer; Value: Byte; Count: Word);

function __APCVolatileLoad32(Address: PLongWord): LongWord;
procedure __APCVolatileStore32(Address: PLongWord; Value: LongWord);

{ Legacy explicit Word cast from a binary32 value. }
function MikroSingleToWord(Value: Single): Word;

{ Legacy implicit Byte/Word narrowing truncates binary64 toward zero first. }
function MikroTruncExtendedToUnsigned(Value: Double): LongWord;

{ Signed LongInt conversion clamps out-of-range values by sign. }
function MikroTruncExtendedToSigned(Value: Double): LongInt;

{ Truncation for a proven nonnegative binary32 value in the Word range. }
function MikroTruncPositiveSingleToWord(Value: Single): Word;

{ VAR overloads require integer storage of the exact width. }
function MikroByteSlot(var Value: Byte; Index: Byte): PByte; overload; inline;
function MikroByteSlot(var Value: ShortInt; Index: Byte): PByte; overload; inline;
function MikroByteSlot(var Value: Word; Index: Byte): PByte; overload; inline;
function MikroByteSlot(var Value: SmallInt; Index: Byte): PByte; overload; inline;
function MikroByteSlot(var Value: LongWord; Index: Byte): PByte; overload; inline;
function MikroByteSlot(var Value: LongInt; Index: Byte): PByte; overload; inline;
function MikroByteSlot(var Value: QWord; Index: Byte): PByte; overload; inline;
function MikroByteSlot(var Value: Int64; Index: Byte): PByte; overload; inline;

{ Extract bytes from representation, never convert a float to an integer. }
function MikroLo32(Value: LongWord): Byte; overload; inline;
function MikroLo32(Value: LongInt): Byte; overload; inline;
function MikroLo32(Value: QWord): Byte; overload; inline;
function MikroLo32(Value: Int64): Byte; overload; inline;
function MikroLo32(Value: Single): Byte; overload; inline;
function MikroLo32(Value: Double): Byte; overload; inline;
function MikroHi32(Value: LongWord): Byte; overload; inline;
function MikroHi32(Value: LongInt): Byte; overload; inline;
function MikroHi32(Value: QWord): Byte; overload; inline;
function MikroHi32(Value: Int64): Byte; overload; inline;
function MikroHi32(Value: Single): Byte; overload; inline;
function MikroHi32(Value: Double): Byte; overload; inline;
function MikroHigher32(Value: LongWord): Byte; overload; inline;
function MikroHigher32(Value: LongInt): Byte; overload; inline;
function MikroHigher32(Value: QWord): Byte; overload; inline;
function MikroHigher32(Value: Int64): Byte; overload; inline;
function MikroHigher32(Value: Single): Byte; overload; inline;
function MikroHigher32(Value: Double): Byte; overload; inline;
function MikroHighest32(Value: LongWord): Byte; overload; inline;
function MikroHighest32(Value: LongInt): Byte; overload; inline;
function MikroHighest32(Value: QWord): Byte; overload; inline;
function MikroHighest32(Value: Int64): Byte; overload; inline;
function MikroHighest32(Value: Single): Byte; overload; inline;
function MikroHighest32(Value: Double): Byte; overload; inline;

implementation

function __APCVolatileLoad32(Address: PLongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

procedure __APCVolatileStore32(Address: PLongWord; Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

function MikroTruncPositiveSingleToWord(Value: Single): Word;
var Bits, Exponent, Significand: LongWord;
begin
  Move(Value, Bits, SizeOf(Bits));
  Exponent := (Bits shr 23) and $FF;
  if Exponent < 127 then Exit(0);
  Significand := (Bits and $7FFFFF) or $800000;
  Result := Word(Significand shr (150 - Exponent));
end;

{$if defined(FPUVFPV3_D16) or defined(FPUFPV4_S16)}
function MikroSingleToWord(Value: Single): Word; assembler; nostackframe;
asm
  vmov s0, r0
  vcvt.u32.f32 s0, s0
  vmov r0, s0
  uxth r0, r0
end;
{$else}
function MikroSingleToWord(Value: Single): Word;
var Bits, Exponent, Significand: LongWord;
begin
  Move(Value, Bits, SizeOf(Bits));
  if (Bits and $80000000 <> 0) or (Bits > $7F800000) then Exit(0);
  Exponent := Bits shr 23;
  if Exponent < 127 then Exit(0);
  if Exponent >= 159 then Exit(High(Word));
  Significand := (Bits and $7FFFFF) or $800000;
  if Exponent <= 150 then
    Result := Word(Significand shr (150 - Exponent))
  else
    Result := Word(Significand shl (Exponent - 150));
end;
{$endif}

{$if defined(FPUVFPV3_D16)}
function TruncExtendedUnsigned(Value: Double): LongWord; assembler; nostackframe;
asm
  vmov d0, r0, r1
  vcvt.u32.f64 s0, d0
  vmov r0, s0
end;

function TruncExtendedSigned(Value: Double): LongWord; assembler; nostackframe;
asm
  vmov d0, r0, r1
  vcvt.s32.f64 s0, d0
  vmov r0, s0
end;
{$endif}

function MikroTruncExtendedToUnsigned(Value: Double): LongWord;
var Bits: QWord;
    Negative: Boolean;
    Exponent: LongWord;
begin
  Move(Value, Bits, SizeOf(Bits));
  Negative := Bits shr 63 <> 0;
  Exponent := LongWord((Bits shr 52) and $7FF);
  if Exponent < 1023 then Exit(0);
  if Negative and (Exponent >= 1054) then Exit($80000000);
  if Exponent >= 1055 then Exit($FFFFFFFF);
  {$if defined(FPUVFPV3_D16)}
  if Negative then
    Result := TruncExtendedSigned(Value)
  else
    Result := TruncExtendedUnsigned(Value);
  {$else}
  Result := LongWord(((Bits and QWord($000FFFFFFFFFFFFF)) or QWord($0010000000000000))
                     shr (1075 - Exponent));
  if Negative then
    Result := LongWord(0) - Result;
  {$endif}
end;

function MikroTruncExtendedToSigned(Value: Double): LongInt;
var Bits: QWord;
begin
  Move(Value, Bits, SizeOf(Bits));
  { Include infinity and NaNs before VCVT. The legacy helper uses the sign
    bit even when the binary64 value is unordered. }
  if ((Bits shr 52) and $7FF) >= 1054 then
  begin
    if Bits shr 63 <> 0 then Exit(Low(LongInt));
    Exit(High(LongInt));
  end;
  {$if defined(FPUVFPV3_D16)}
  Result := LongInt(TruncExtendedSigned(Value));
  {$else}
  { Within the signed range both paths truncate to identical low bits. }
  Result := LongInt(MikroTruncExtendedToUnsigned(Value));
  {$endif}
end;

function CheckedByteSlot(Address: Pointer; Index, Width: Byte): PByte; inline;
begin
  if Index >= Width then Halt(220);
  Result := PByte(Address)+Index;
end;

function MikroByteSlot(var Value: Byte; Index: Byte): PByte;
begin Result := CheckedByteSlot(@Value, Index, SizeOf(Value)); end;

function MikroByteSlot(var Value: ShortInt; Index: Byte): PByte;
begin Result := CheckedByteSlot(@Value, Index, SizeOf(Value)); end;

function MikroByteSlot(var Value: Word; Index: Byte): PByte;
begin Result := CheckedByteSlot(@Value, Index, SizeOf(Value)); end;

function MikroByteSlot(var Value: SmallInt; Index: Byte): PByte;
begin Result := CheckedByteSlot(@Value, Index, SizeOf(Value)); end;

function MikroByteSlot(var Value: LongWord; Index: Byte): PByte;
begin Result := CheckedByteSlot(@Value, Index, SizeOf(Value)); end;

function MikroByteSlot(var Value: LongInt; Index: Byte): PByte;
begin Result := CheckedByteSlot(@Value, Index, SizeOf(Value)); end;

function MikroByteSlot(var Value: QWord; Index: Byte): PByte;
begin Result := CheckedByteSlot(@Value, Index, SizeOf(Value)); end;

function MikroByteSlot(var Value: Int64; Index: Byte): PByte;
begin Result := CheckedByteSlot(@Value, Index, SizeOf(Value)); end;

procedure MikroMemcpy(Destination, Source: Pointer; Count: Word);
var DestByte, SourceByte: PByte;
    Remaining: LongWord;
begin
  DestByte := PByte(Destination);
  SourceByte := PByte(Source);
  Remaining := Count;
  if Remaining = 0 then Exit;
  repeat
    DestByte^ := SourceByte^;
    Inc(DestByte);
    Inc(SourceByte);
    Dec(Remaining);
  until Remaining = 0;
end;

{ Keep the legacy Byte accesses even when Destination points at MMIO. }
procedure MikroMemSet(Destination: Pointer; Value: Byte; Count: Word);
var DestByte: PByte;
begin
  DestByte := PByte(Destination);
  while Count <> 0 do begin
    DestByte^ := Value;
    Inc(DestByte);
    Dec(Count);
  end;
end;

function MikroLo32(Value: LongWord): Byte;
begin Result := Byte((Value shr 0) and $FF); end;

function MikroLo32(Value: LongInt): Byte;
begin Result := Byte((Value shr 0) and $FF); end;

function MikroLo32(Value: QWord): Byte;
begin Result := Byte((Value shr 0) and $FF); end;

function MikroLo32(Value: Int64): Byte;
begin Result := Byte((Value shr 0) and $FF); end;

function MikroLo32(Value: Single): Byte;
var Bits: LongWord;
begin
  Move(Value, Bits, SizeOf(Value));
  Result := Byte((Bits shr 0) and $FF);
end;

function MikroLo32(Value: Double): Byte;
var Bits: QWord;
begin
  Move(Value, Bits, SizeOf(Value));
  Result := Byte((Bits shr 0) and $FF);
end;

function MikroHi32(Value: LongWord): Byte;
begin Result := Byte((Value shr 8) and $FF); end;

function MikroHi32(Value: LongInt): Byte;
begin Result := Byte((Value shr 8) and $FF); end;

function MikroHi32(Value: QWord): Byte;
begin Result := Byte((Value shr 8) and $FF); end;

function MikroHi32(Value: Int64): Byte;
begin Result := Byte((Value shr 8) and $FF); end;

function MikroHi32(Value: Single): Byte;
var Bits: LongWord;
begin
  Move(Value, Bits, SizeOf(Value));
  Result := Byte((Bits shr 8) and $FF);
end;

function MikroHi32(Value: Double): Byte;
var Bits: QWord;
begin
  Move(Value, Bits, SizeOf(Value));
  Result := Byte((Bits shr 8) and $FF);
end;

function MikroHigher32(Value: LongWord): Byte;
begin Result := Byte((Value shr 16) and $FF); end;

function MikroHigher32(Value: LongInt): Byte;
begin Result := Byte((Value shr 16) and $FF); end;

function MikroHigher32(Value: QWord): Byte;
begin Result := Byte((Value shr 16) and $FF); end;

function MikroHigher32(Value: Int64): Byte;
begin Result := Byte((Value shr 16) and $FF); end;

function MikroHigher32(Value: Single): Byte;
var Bits: LongWord;
begin
  Move(Value, Bits, SizeOf(Value));
  Result := Byte((Bits shr 16) and $FF);
end;

function MikroHigher32(Value: Double): Byte;
var Bits: QWord;
begin
  Move(Value, Bits, SizeOf(Value));
  Result := Byte((Bits shr 16) and $FF);
end;

function MikroHighest32(Value: LongWord): Byte;
begin Result := Byte((Value shr 24) and $FF); end;

function MikroHighest32(Value: LongInt): Byte;
begin Result := Byte((Value shr 24) and $FF); end;

function MikroHighest32(Value: QWord): Byte;
begin Result := Byte((Value shr 24) and $FF); end;

function MikroHighest32(Value: Int64): Byte;
begin Result := Byte((Value shr 24) and $FF); end;

function MikroHighest32(Value: Single): Byte;
var Bits: LongWord;
begin
  Move(Value, Bits, SizeOf(Value));
  Result := Byte((Bits shr 24) and $FF);
end;

function MikroHighest32(Value: Double): Byte;
var Bits: QWord;
begin
  Move(Value, Bits, SizeOf(Value));
  Result := Byte((Bits shr 24) and $FF);
end;

end.
