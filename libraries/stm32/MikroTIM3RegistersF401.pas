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

function APCTIM3ScaledCount(Operand: LongWord; Factor: Single): LongWord;
var Bits, Exponent: LongWord;
    Product: QWord;
begin
  Move(Factor, Bits, SizeOf(Bits));
  Exponent := (Bits shr 23) and $FF;
  if (Operand > 65535) or ((Bits and $80000000) <> 0) or (Exponent = $FF) then Halt(214);
  Result := 0;
  if (Operand <> 0) and (Exponent > 110) then begin
    if Exponent >= 143 then Halt(214);
    { Operand is exactly representable. Truncating the positive binary32
      product and then truncating to an integer gives the same floor as the
      dyadic product, without touching SOFT rounding state or FPSCR. }
    Product := QWord(Operand) * ((Bits and $7FFFFF) or $800000);
    Product := Product shr (150-Exponent);
    if Product > 65535 then Halt(214);
    Result := LongWord(Product);
  end;
end;

procedure APCTIM3WriteScaledCompare(Offset, Operand: LongWord; Factor: Single);
var Count: LongWord;
begin
  Count := APCTIM3ScaledCount(Operand, Factor);
  StoreRegister(APCTIM3CompareAddress(Offset), Count);
end;

end.
