unit APCGozWindowReal;
{$mode objfpc}{$H-}{$R-}{$Q-}

interface

function ParseDecimal(const Source: array of Byte): System.Single;
procedure VectorCosSin(Lx, Ly, Sx, Sy: System.Single; var CosFi, SinFi: System.Single);

function VectorAngle(var Dy, Dx: System.Single): System.Single;
function LegacyF32ToUInt32(Value: System.Single): System.LongWord;
function LegacyF32ToInt32(Value: System.Single): System.LongInt;
function LegacyF32Adjustment(Delta, Divisor: System.Single; var Value: System.LongInt;
                            Subtract: System.Boolean): System.LongInt;

implementation

function LegacyF32Adjustment(Delta, Divisor: System.Single; var Value: System.LongInt;
                            Subtract: System.Boolean): System.LongInt; assembler; nostackframe;
asm
  vmov s1, r0
  vmov s0, r1
  vdiv.f32 s1, s1, s0
  vldr s0, [r2]
  vcvt.f32.s32 s0, s0
  cbz r3, .LAdjustAdd
  vsub.f32 s0, s0, s1
  b .LAdjustFinish
.LAdjustAdd:
  vadd.f32 s0, s0, s1
.LAdjustFinish:
  vcvtr.s32.f32 s0, s0
  vmov r0, s0
end;

function LegacyF32ToUInt32(Value: System.Single): System.LongWord; assembler; nostackframe;
asm
  vmov s0, r0
  vcvtr.u32.f32 s0, s0
  vmov r0, s0
end;

function LegacyF32ToInt32(Value: System.Single): System.LongInt; assembler; nostackframe;
asm
  vmov s0, r0
  vcvtr.s32.f32 s0, s0
  vmov r0, s0
end;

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

function LegacyVectorSqrt(Value: System.Single): System.Single; assembler; nostackframe;
asm
  vmov s1, r0
  movs r0, #0
  vmov s3, r0
  vcmpe.f32 s1, s3
  vmrs APSR_nzcv, FPSCR
  bgt .LVectorSqrtPositive
  b .LVectorSqrtDone
.LVectorSqrtPositive:
  movs r2, #127
  lsls r2, r2, #23
  vmov s3, r2
  vcmpe.f32 s1, s3
  vmrs APSR_nzcv, FPSCR
  bge .LVectorSqrtInput
  vdiv.f32 s2, s3, s1
  b .LVectorSqrtSeed
.LVectorSqrtInput:
  vmov.f32 s2, s1
.LVectorSqrtSeed:
  // frexp stores exponent minus 126 in a signed byte. The halved exponent
  // added to 126 is always in the normal exponent range.
  vmov r0, s2
  ubfx r1, r0, #23, #8
  subs r1, r1, #126
  sxtb r1, r1
  lsrs r2, r1, #31
  adds r1, r1, r2
  asrs r1, r1, #1
  adds r1, r1, #126
  bfi r0, r1, #23, #8
  vmov s2, r0
  vcmpe.f32 s1, s3
  vmrs APSR_nzcv, FPSCR
  bge .LVectorSqrtIterate
  vdiv.f32 s2, s3, s2
.LVectorSqrtIterate:
  movs r2, #128
  lsls r2, r2, #23
  vmov s3, r2
  movs r1, #19
.LVectorSqrtLoop:
  vdiv.f32 s0, s1, s2
  vadd.f32 s0, s0, s2
  vdiv.f32 s0, s0, s3
  vcmpe.f32 s0, s2
  vmrs APSR_nzcv, FPSCR
  beq .LVectorSqrtResult
  vmov.f32 s2, s0
  subs r1, r1, #1
  bne .LVectorSqrtLoop
.LVectorSqrtResult:
  vmov r0, s2
.LVectorSqrtDone:
end;

{ Base ARM ABI: binary32 inputs in R0-R3, then the two VAR addresses
  on the stack. Preserve the address order even when they alias. }
procedure VectorCosSin(Lx, Ly, Sx, Sy: System.Single; var CosFi, SinFi: System.Single); assembler; nostackframe;
asm
  push {r4, r5, r6, lr}
  ldr r4, [sp, #16]
  ldr r5, [sp, #20]
  vpush {s16-s19}
  vmov s16, r0
  vmov s17, r1
  vmov s18, r2
  vmov s19, r3

  vmul.f32 s1, s16, s16
  vmul.f32 s0, s17, s17
  vadd.f32 s0, s1, s0
  vmov r0, s0
  bl LegacyVectorSqrt
  mov r6, r0
  vmul.f32 s1, s18, s18
  vmul.f32 s0, s19, s19
  vadd.f32 s0, s1, s0
  vmov r0, s0
  bl LegacyVectorSqrt
  vmov s0, r0
  vmov s1, r6
  vmul.f32 s2, s1, s0
  movs r0, #0
  vmov s0, r0
  vcmpe.f32 s2, s0
  vmrs APSR_nzcv, FPSCR
  bne .LVectorNonzero
  movs r0, #127
  lsls r0, r0, #23
  vmov s1, r0
  vstr s1, [r4]
  vstr s0, [r5]
  b .LVectorDone
.LVectorNonzero:
  vmul.f32 s1, s16, s18
  vmul.f32 s0, s17, s19
  vadd.f32 s0, s1, s0
  vdiv.f32 s0, s0, s2
  vstr s0, [r4]

  vldr s0, [r4]
  vmul.f32 s1, s0, s0
  movs r0, #127
  lsls r0, r0, #23
  vmov s0, r0
  vsub.f32 s0, s0, s1
  vmov r0, s0
  bl LegacyVectorSqrt
  vmov s0, r0
  vstr s0, [r5]

  vmul.f32 s1, s16, s19
  vmul.f32 s0, s17, s18
  vsub.f32 s0, s1, s0
  movs r0, #0
  vmov s1, r0
  vcmpe.f32 s0, s1
  vmrs APSR_nzcv, FPSCR
  bge .LVectorDone
  vldr s0, [r5]
  vneg.f32 s0, s0
  vstr s0, [r5]
.LVectorDone:
  vpop {s16-s19}
  ldmia sp!, {r4, r5, r6, lr}
end;


const
  { Binary32 coefficients and the two angle constants measured in the archive. }
  AngleNumerator: array[0..5] of LongWord =
    ($42043C06, $426A9F7D, $4201905C, $40BB4D60, $3E47EC51, $BB1F8DDE);
  AngleDenominator: array[0..4] of LongWord =
    ($42043C06, $428B59C0, $42440474, $414F9BF9, $3F800000);
  AnglePi = $40490FDB;
  AngleHalfPi = $3FC90FDB;
  CompareGreater = 2;
  CompareUnordered = 3;
  CompareEqual = 6;
  CompareLess = 8;

function BitsToSingle(Bits: LongWord): System.Single; inline;
begin
  Result := System.PSingle(@Bits)^;
end;

function CompareAngles(Left, Right: System.Single): LongWord; assembler; nostackframe;
asm
  vmov s0, r0
  vmov s1, r1
  vcmpe.f32 s0, s1
  vmrs r0, FPSCR
  lsrs r0, r0, #28
end;

function AngleNegative(Value: System.Single): Boolean; inline;
begin
  Result := CompareAngles(Value, 0.0) in [CompareUnordered, CompareLess];
end;

function AngleMagnitude(Value: System.Single): System.Single; inline;
begin
  if AngleNegative(Value) then Result := -Value
  else Result := Value;
end;

function AnglePolynomial(Value: System.Single; const Coefficients: array of LongWord): System.Single;
var Index: SizeInt;
begin
  Result := BitsToSingle(Coefficients[High(Coefficients)]);
  for Index := High(Coefficients)-1 downto 0 do begin
    Result := Value*Result;
    Result := Result+BitsToSingle(Coefficients[Index]);
  end;
end;

function AngleAtan(Value: System.Single): System.Single;
var Magnitude, Square, Numerator, Denominator: System.Single;
    Reciprocal: Boolean;
begin
  Magnitude := AngleMagnitude(Value);
  if CompareAngles(Magnitude, 0.0) = CompareEqual then Exit(0.0);
  Reciprocal := CompareAngles(Magnitude, 1.0) = CompareGreater;
  if Reciprocal then Magnitude := 1.0/Magnitude;
  Square := Magnitude*Magnitude;
  Numerator := Magnitude*AnglePolynomial(Square, AngleNumerator);
  Denominator := AnglePolynomial(Square, AngleDenominator);
  Result := Numerator/Denominator;
  if Reciprocal then Result := BitsToSingle(AngleHalfPi)-Result;
  if AngleNegative(Value) then Result := -Result;
end;

function AngleFromComponents(Dy, Dx: System.Single): System.Single;
var AbsDx, AbsDy: System.Single;
begin
  AbsDx := AngleMagnitude(Dx);
  AbsDy := AngleMagnitude(Dy);
  if CompareAngles(AbsDx, AbsDy) in [CompareUnordered, CompareLess] then begin
    Result := -AngleAtan(Dx/Dy);
    if AngleNegative(Dy) then Result := Result-BitsToSingle(AngleHalfPi)
    else Result := Result+BitsToSingle(AngleHalfPi);
  end else begin
    Result := AngleAtan(Dy/Dx);
    if AngleNegative(Dx) then begin
      if AngleNegative(Dy) then Result := Result-BitsToSingle(AnglePi)
      else Result := Result+BitsToSingle(AnglePi);
    end;
  end;
end;

function VectorAngle(var Dy, Dx: System.Single): System.Single; assembler; nostackframe;
asm
  // The legacy wrapper reads Dx before Dy and uses two word loads,
  // including when the two VAR addresses refer to one value.
  ldr r1, [r1]
  ldr r0, [r0]
  b AngleFromComponents
end;

end.
