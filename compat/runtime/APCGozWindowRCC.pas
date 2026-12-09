unit APCGozWindowRCC;
{$mode objfpc}{$H-}{$R-}{$Q-}
interface
{$ifndef FPC_MCU_STM32F767ZI}
{$fatal APCGozWindowRCC requires STM32F767ZI}
{$endif}

procedure UpdateClockRegister(Address, ClearMask, SetMask: LongWord);
procedure EnableClock(Address, Mask: LongWord);

implementation

procedure UpdateWord(Address, ClearMask, SetMask: LongWord); assembler; nostackframe;
asm
  ldr r3, [r0]
  bic r3, r3, r1
  orr r3, r3, r2
  str r3, [r0]
end;

procedure UpdateClockRegister(Address, ClearMask, SetMask: LongWord);
begin
  case Address of
    $40023808, $40023830, $40023834, $40023838, $40023840, $40023844:
      UpdateWord(Address, ClearMask, SetMask);
  else
    Halt(208);
  end;
end;

procedure EnableClock(Address, Mask: LongWord);
begin
  UpdateClockRegister(Address, 0, Mask);
  asm
    nop
  end;
end;

end.
