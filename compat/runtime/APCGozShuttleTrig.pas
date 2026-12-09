unit APCGozShuttleTrig;
{$mode objfpc}{$H-}{$R-}{$Q-}{$J-}
interface

const
  { Binary32 literals from the archived call sites. }
  RadiansPerDegree: Single = 0.01745329238474369;
  LighthouseLimitRadians: Single = 0.4363323152065277;
  LidarStepRadians: Single = 0.0029088822193443775;

function LegacySin(Value: Single): Single;
function LegacyCos(Value: Single): Single;
implementation

const
  Numerator: array[0..4] of LongWord =
    ($484AF3EC, $C7959535, $45DCC117, $C36DDBFD, $4033B372);
  Denominator: array[0..3] of LongWord =
    ($4801342B, $45B09D7F, $42D9FFE7, $3F800000);
  QuarterTurn = $3FC90FDB;
  HalfTurn = $40490FDB;
  ThreeQuartersTurn = $4096CBE4;
  FullTurn = $40C90FDB;

function Bits(Value: LongWord): Single; inline;
begin
  Result := PSingle(@Value)^;
end;

function FloorSmall(Value: Single): Single; assembler; nostackframe;
asm
  vmov s0, r0
  vcvt.s32.f32 s0, s0
  vcvt.f32.s32 s0, s0
  vmov r0, s0
end;

{ The archived VCMPE followed by BGE takes the alternate path for NaNs. }
function NegativeOrUnordered(Value: Single): Boolean; assembler; nostackframe;
asm
  vmov s0, r0
  movs r0, #0
  vmov s1, r0
  vcmpe.f32 s0, s1
  vmrs APSR_nzcv, FPSCR
  ite lt
  movlt r0, #1
  movge r0, #0
end;

function LegacyFloor(Value: Single): Single;
var Exponent: ShortInt;
begin
  { Match the archived signed-byte exponent, including the wrap for NaN and infinity. }
  Exponent := ShortInt(((PLongWord(@Value)^ shr 23) and $FF) - 127);
  if Exponent < 0 then begin
    if NegativeOrUnordered(Value) then Result := -1.0
    else Result := 0.0;
  end else if Exponent > 24 then Result := Value
  else begin
    Result := FloorSmall(Value);
    if Result > Value then Result := Result - 1.0;
  end;
end;

function Horner(Value: Single; const Coefficients: array of LongWord): Single;
var Index: LongInt;
begin
  Index := High(Coefficients);
  Result := Bits(Coefficients[Index]);
  while Index > 0 do begin
    Result := Value * Result;
    Dec(Index);
    Result := Result + Bits(Coefficients[Index]);
  end;
end;

function LegacySin(Value: Single): Single;
var Cycles, Phase, PhaseSquared, Dividend: Single;
    Negative: Boolean;
begin
  Negative := NegativeOrUnordered(Value);
  if Negative then Value := -Value;
  Cycles := Value / Bits(FullTurn);
  Phase := Cycles - LegacyFloor(Cycles);
  Phase := 4.0 * Phase;
  if Phase > 2.0 then begin
    Phase := Phase - 2.0;
    Negative := not Negative;
  end;
  if Phase > 1.0 then Phase := 2.0 - Phase;
  PhaseSquared := Phase * Phase;
  Dividend := Phase * Horner(PhaseSquared, Numerator);
  Result := Dividend / Horner(PhaseSquared, Denominator);
  if Negative then Result := -Result;
end;

function LegacyCos(Value: Single): Single;
begin
  if Value > Bits(HalfTurn) then Value := Value - Bits(ThreeQuartersTurn)
  else Value := Value + Bits(QuarterTurn);
  Result := LegacySin(Value);
end;

end.
