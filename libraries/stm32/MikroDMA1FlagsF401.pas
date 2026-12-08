unit MikroDMA1FlagsF401;
{$mode objfpc}{$H-}{$B-}
{$if not (defined(FPC_MCU_STM32F401CC) or defined(FPC_MCU_STM32F401RC) or defined(FPC_MCU_STM32F401RE))}
  {$fatal MikroDMA1FlagsF401 requires an STM32F401CC/RC/RE target}
{$endif}

interface

function APCDMA1TestFlag(HighRegister, BitIndex: LongWord): Boolean;
procedure APCDMA1ClearFlag(HighRegister, BitIndex, Value: LongWord);

implementation

const
  DMA1Status = $40026000;
  DMA1Clear = $40026008;
  ValidFlags = $0F7D0F7D;

function LoadRegister(Address: LongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

procedure StoreRegister(Address, Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

function FlagMask(HighRegister, BitIndex: LongWord): LongWord;
begin
  if (HighRegister > 1) or (BitIndex > 31) then Halt(212);
  Result := LongWord(1) shl BitIndex;
  if (Result and ValidFlags) = 0 then Halt(212);
end;

function APCDMA1TestFlag(HighRegister, BitIndex: LongWord): Boolean;
var Mask: LongWord;
begin
  Mask := FlagMask(HighRegister, BitIndex);
  Result := (LoadRegister(DMA1Status+4*HighRegister) and Mask) <> 0;
end;

procedure APCDMA1ClearFlag(HighRegister, BitIndex, Value: LongWord);
var Mask: LongWord;
begin
  Mask := FlagMask(HighRegister, BitIndex);
  case Value of
    0: ;
    1: StoreRegister(DMA1Clear+4*HighRegister, Mask);
  else
    Halt(212);
  end;
end;

end.
