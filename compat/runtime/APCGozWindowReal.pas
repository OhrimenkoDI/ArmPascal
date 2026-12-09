unit APCGozWindowReal;
{$mode objfpc}{$H-}{$R-}{$Q-}

interface

function ParseDecimal(const Source: array of Byte): System.Single;
procedure VectorCosSin(Lx, Ly, Sx, Sy: System.Single; var CosFi, SinFi: System.Single);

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

end.
