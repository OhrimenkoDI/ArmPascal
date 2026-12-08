unit ArmSerialBitsF401;
{$mode objfpc}{$H-}{$R-}{$Q-}
interface
{$ifndef FPC_MCU_STM32F401CC}
{$ifndef FPC_MCU_STM32F401RC}
{$ifndef FPC_MCU_STM32F401RE}
{$fatal ArmSerialBitsF401 requires STM32F401CC/RC/RE}
{$endif}{$endif}{$endif}

{ Explicit bounded register operations; no clock, pin or DMA initialization.
  Value must be ordinary writable RAM, separate from peripheral registers. }
function SerialBitRead(Address, BitIndex: LongWord; var Value: LongWord): Boolean;
function SerialBitWrite(Address, BitIndex, Value: LongWord): Boolean;

implementation

function LoadRegister(Address: LongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

procedure StoreRegister(Address, Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

function ControlMask(Address: LongWord): LongWord;
begin
  case Address of
    $4001100C: Result := $10;  { USART1_CR1.IDLEIE }
    $40011010: Result := $800; { USART1_CR2.CLKEN }
    $40011014: Result := $C0;  { USART1_CR3.DMAR/DMAT }
  else Result := 0;
  end;
end;

function SerialBitRead(Address, BitIndex: LongWord; var Value: LongWord): Boolean;
var Mask, Allowed: LongWord;
begin
  Result := False;
  if BitIndex > 31 then Exit;
  Mask := LongWord(1) shl BitIndex;
  Allowed := ControlMask(Address);
  case Address of
    $40011000: Allowed := $40;       { USART1_SR.TC }
    $40026404: Allowed := $0C400C40; { DMA2_HISR FE/HT/TC streams 5 and 7 }
  end;
  if (Mask and Allowed) = 0 then Exit;
  Value := (LoadRegister(Address) shr BitIndex) and 1;
  Result := True;
end;

function SerialBitWrite(Address, BitIndex, Value: LongWord): Boolean;
var Mask: LongWord;
begin
  Result := False;
  if (BitIndex > 31) or (Value > 1) then Exit;
  Mask := LongWord(1) shl BitIndex;
  if (Mask and ControlMask(Address)) <> 0 then begin
    { Atomic bit-band access is used only for the four ordinary RW bits. }
    StoreRegister($42000000 + (Address - $40000000) * 32 + BitIndex * 4, Value);
  end else if (Address = $4002640C) and ((Mask and $0C400C40) <> 0) then begin
    { DMA flags: write-one-to-clear, never read/modify/write this register. }
    if Value = 1 then StoreRegister(Address, Mask);
  end else if (Address = $40011000) and (BitIndex = 6) then begin
    { TC is rc_w0. Ones preserve CTS/LBD/RXNE; reserved bits remain zero.
      A write of one cannot set TC and requires no bus transaction. }
    if Value = 0 then StoreRegister(Address, $320);
  end else Exit;
  Result := True;
end;

end.
