unit MikroGozWindowStartupFP;
{$mode objfpc}{$H-}{$B-}{$J-}
{$ifndef FPC_MCU_STM32F767ZI}
  {$fatal MikroGozWindowStartupFP requires STM32F767ZI}
{$endif}

interface

procedure GozWindowInitFP(var A, N, CosA, SinA, ResCosA, ResSinA, Res, B: Single);

implementation

type
  TStartupValue = (Cosine, Sine, PoweredCosine, ScaledSine, SquareLength,
                   Magnitude, NormalCosine, NormalSine, Degrees, Power);
  TStartupBits = array[TStartupValue] of LongWord;
const
  FixedAngle = $3F060A92;
  FixedExponent = $3DCCCCCD;
  RoundingShift = 22;
  RoundingMask = 3;
  ConditionFlags = $F0000000;
  CarryFlag = $20000000;
  InexactFlag = $00000010;
  { Trace from the pinned GOZ-Window diagnostic assignments. For this
    positive finite input, down and toward-zero give the same Real32 stores. }
  StartupBits: array[0..2] of TStartupBits = (
    ($3F5DB3D7,$3F000000,$3F7C5812,$3D691AFD,$3F7991C4,$3F7CC3A6,$3F7F930B,$3D6C16EA,$405379BD,$3F6FF5E6),
    ($3F5DB3D8,$3F000001,$3F7C5813,$3D691B00,$3F7991C7,$3F7CC3A8,$3F7F930B,$3D6C16EC,$405379BF,$3F6FF5E6),
    ($3F5DB3D7,$3F000000,$3F7C5812,$3D691AFD,$3F7991C3,$3F7CC3A5,$3F7F930C,$3D6C16EB,$405379BB,$3F6FF5E5)
  );

function ReadFPStatus: LongWord; assembler; nostackframe;
asm
  vmrs r0, fpscr
end;

procedure WriteFPStatus(Value: LongWord); assembler; nostackframe;
asm
  vmsr fpscr, r0
end;

procedure StoreBits(var Destination: Single; Bits: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

procedure GozWindowInitFP(var A, N, CosA, SinA, ResCosA, ResSinA, Res, B: Single);
var Status, Rounding: LongWord;
    Bits: ^TStartupBits;
begin
  Status := ReadFPStatus;
  Rounding := (Status shr RoundingShift) and RoundingMask;
  if Rounding > High(StartupBits) then Rounding := High(StartupBits);
  Bits := @StartupBits[Rounding];
  StoreBits(A, FixedAngle);
  StoreBits(N, FixedExponent);
  StoreBits(CosA, Bits^[Cosine]);
  StoreBits(SinA, Bits^[Sine]);
  StoreBits(ResCosA, Bits^[PoweredCosine]);
  StoreBits(ResSinA, Bits^[ScaledSine]);
  StoreBits(Res, Bits^[SquareLength]);
  StoreBits(Res, Bits^[Magnitude]);
  StoreBits(ResCosA, Bits^[NormalCosine]);
  StoreBits(ResSinA, Bits^[NormalSine]);
  StoreBits(Res, Bits^[Degrees]);
  StoreBits(B, FixedExponent);
  StoreBits(Res, Bits^[Power]);
  WriteFPStatus((Status and not LongWord(ConditionFlags)) or CarryFlag or InexactFlag);
end;

end.
