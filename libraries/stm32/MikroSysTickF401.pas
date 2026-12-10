unit MikroSysTickF401;
{$mode objfpc}{$H-}{$R-}{$Q-}
interface
{$ifndef FPC_MCU_STM32F401CC}
{$ifndef FPC_MCU_STM32F401RC}
{$ifndef FPC_MCU_STM32F401RE}
{$ifndef FPC_MCU_STM32F767ZI}
{$ifndef FPC_MCU_STM32H743VI}
{$ifndef FPC_MCU_STM32H723ZG}
{$fatal SysTick requires a verified STM32F401, STM32F767ZI, STM32H743VI or STM32H723ZG target}
{$endif}{$endif}{$endif}{$endif}{$endif}{$endif}
function APCSysTickReadCtrl: LongWord;
function APCSysTickReadLoad: LongWord;
function APCSysTickReadVal: LongWord;
{$if defined(FPC_MCU_STM32H743VI) or defined(FPC_MCU_STM32H723ZG)}
function APCSysTickXorVal(Mask: LongWord): LongWord;
{$endif}
{$ifdef FPC_MCU_STM32F767ZI}
function APCSysTickReadElapsed(HighByte: Byte): LongWord;
{$endif}
function APCSysTickReadField(Bit: LongWord): LongWord;
procedure APCSysTickWriteCtrl(Value: LongWord);
procedure APCSysTickWriteLoad(Value: LongWord);
procedure APCSysTickWriteVal(Value: LongWord);
procedure APCSysTickWriteField(Bit, Value: LongWord);
implementation
function LoadRegister(Address: LongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;
procedure StoreRegister(Address, Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;
procedure CompleteControl; assembler; nostackframe;
asm
  dsb
  isb
end;
function APCSysTickReadCtrl: LongWord;
begin Result := LoadRegister($E000E010); end;
function APCSysTickReadLoad: LongWord;
begin Result := LoadRegister($E000E014); end;
function APCSysTickReadVal: LongWord;
begin Result := LoadRegister($E000E018); end;
{$if defined(FPC_MCU_STM32H743VI) or defined(FPC_MCU_STM32H723ZG)}
function APCSysTickXorVal(Mask: LongWord): LongWord;
begin Result := LoadRegister($E000E018) xor Mask; end;
{$endif}
{$ifdef FPC_MCU_STM32F767ZI}
function APCSysTickReadElapsed(HighByte: Byte): LongWord;
var Current: LongWord;
begin
  Current := LoadRegister($E000E018);
  Result := (LongWord(HighByte) shl 24) or ((LongWord(0) - Current) and $00FFFFFF);
end;
{$endif}
function APCSysTickReadField(Bit: LongWord): LongWord;
begin
  if (Bit > 2) and (Bit <> 16) then Halt(207);
  Result := (LoadRegister($E000E010) shr Bit) and 1;
end;
procedure APCSysTickWriteCtrl(Value: LongWord);
begin
  if Value > 7 then Halt(207);
  StoreRegister($E000E010, Value); CompleteControl;
end;
procedure APCSysTickWriteLoad(Value: LongWord);
begin
  if Value > $00FFFFFF then Halt(207);
  StoreRegister($E000E014, Value);
end;
procedure APCSysTickWriteVal(Value: LongWord);
begin
  if Value > $00FFFFFF then Halt(207);
  { Hardware clears CURRENT and COUNTFLAG for every permitted value. }
  StoreRegister($E000E018, Value);
end;
procedure APCSysTickWriteField(Bit, Value: LongWord);
var Previous, Mask: LongWord;
begin
  if (Bit > 2) or (Value > 1) then Halt(207);
  Mask := LongWord(1) shl Bit;
  { This read clears COUNTFLAG, just like a source read/modify/write. }
  Previous := LoadRegister($E000E010) and 7;
  StoreRegister($E000E010, (Previous and not Mask) or (Value shl Bit));
  CompleteControl;
end;
end.
