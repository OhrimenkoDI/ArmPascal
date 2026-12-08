unit MikroTIM3RegistersF401;
{$mode objfpc}{$H-}{$B-}
{$if not (defined(FPC_MCU_STM32F401CC) or defined(FPC_MCU_STM32F401RC) or defined(FPC_MCU_STM32F401RE))}
  {$fatal MikroTIM3RegistersF401 requires an STM32F401CC/RC/RE target}
{$endif}

interface

var
  { Numeric absolute references are volatile in the pinned ARM compiler. }
  APCTIM3Registers: array[0..$40 div 4] of LongWord absolute $40000400;
  APCTIM3Aliases: array[0..8*$20+12] of LongWord absolute $42008000;

procedure APCTIM3Write(Offset: LongWord; Value: Int64);
procedure APCTIM3WriteBit(Offset, BitIndex, Value: LongWord);
procedure APCTIM3WriteScaledCompare(Offset, Operand: LongWord; Factor: Single);
function APCTIM3CompareAddress(Offset: LongWord): LongWord;
function APCTIM3CounterValue(Value: Int64): LongWord;
function APCTIM3ScaledCount(Operand: LongWord; Factor: Single): LongWord;

implementation

const
  TIM3 = $40000400;
  TIM3Alias = $42008000;

procedure StoreRegister(Address, Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

function APCTIM3CounterValue(Value: Int64): LongWord;
begin
  if (Value < 0) or (Value > 65535) then Halt(214);
  Result := LongWord(Value);
end;

procedure APCTIM3Write(Offset: LongWord; Value: Int64);
begin
  case Offset of
    $00, $04, $0C, $20: if Value <> 0 then Halt(214);
    $18, $1C: if Value <> $6868 then Halt(214);
    $24, $28, $2C, $34, $38, $3C, $40: Value := APCTIM3CounterValue(Value);
  else
    Halt(214);
  end;
  StoreRegister(TIM3+Offset, LongWord(Value));
end;

procedure APCTIM3WriteBit(Offset, BitIndex, Value: LongWord);
var Allowed: LongWord;
begin
  if (BitIndex > 31) or (Value > 1) then Halt(214);
  if (Offset = $14) and (BitIndex = 0) and (Value = 1) then begin
    StoreRegister(TIM3+$14, 1);
    Exit;
  end;
  case Offset of
    $00: Allowed := $97;
    $04: Allowed := $08;
    $0C: Allowed := $1E1E;
    $20: Allowed := $1111;
  else
    Halt(214);
  end;
  if (Allowed and (LongWord(1) shl BitIndex)) = 0 then Halt(214);
  StoreRegister(TIM3Alias+32*Offset+4*BitIndex, Value);
end;

function APCTIM3CompareAddress(Offset: LongWord): LongWord;
begin
  case Offset of
    $34, $38, $3C, $40: Result := TIM3+Offset;
  else
    Halt(214);
  end;
end;

{ The 16-bit operand times the 24-bit significand fits in 40 bits.
  Shifting right by 8..39 fits in 32 bits and truncates without FPSCR. }
function ShiftProduct40(Operand, Mantissa, Shift: LongWord): LongWord; assembler; nostackframe;
asm
  umull r0, r1, r0, r1
  subs r3, r2, #32
  bpl .LUpperWord
  lsrs r0, r2
  rsbs r2, r3, #0
  lsls r1, r2
  orrs r0, r1
  bx lr
.LUpperWord:
  lsr r0, r1, r3
end;

function APCTIM3ScaledCount(Operand: LongWord; Factor: Single): LongWord;
var FactorBits: record case Byte of 0: (Value: Single); 1: (Raw: LongWord); end;
    Bits, Exponent: LongWord;
begin
  FactorBits.Value := Factor;
  Bits := FactorBits.Raw;
  { This unsigned comparison excludes the sign bit, infinities and NaNs. }
  if (Operand <= 65535) and (Bits < $7F800000) then begin
    Exponent := Bits shr 23;
    if (Operand = 0) or (Exponent <= 110) then Exit(0);
    if Exponent < 143 then begin
      Result := ShiftProduct40(Operand, (Bits and $7FFFFF) or $800000, 150-Exponent);
      if Result <= 65535 then Exit;
    end;
  end;
  Halt(214);
end;

procedure APCTIM3WriteScaledCompare(Offset, Operand: LongWord; Factor: Single);
var Count: LongWord;
begin
  Count := APCTIM3ScaledCount(Operand, Factor);
  StoreRegister(APCTIM3CompareAddress(Offset), Count);
end;

end.
