unit MikroTIM3PinsF401;
{$mode objfpc}{$H-}
{$if not (defined(FPC_MCU_STM32F401CC) or defined(FPC_MCU_STM32F401RC) or defined(FPC_MCU_STM32F401RE))}
  {$fatal MikroTIM3PinsF401 requires an STM32F401CC/RC/RE target}
{$endif}

interface

procedure APCEnableTimer3Clock;
procedure APCConfigureTimer3Pin(Channel: LongWord);

implementation

const
  GPIOA = $40020000;
  GPIOB = $40020400;
  GPIOAClock = $42470600;  { RCC_AHB1ENR bit 0. }
  GPIOBClock = $42470604;  { RCC_AHB1ENR bit 1. }
  TIM3Clock = $42470804;   { RCC_APB1ENR bit 1. }

function LoadRegister(Address: LongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

procedure StoreRegister(Address, Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

procedure CompleteClockEnable; assembler; nostackframe;
asm
  dsb
end;

procedure APCEnableTimer3Clock;
begin
  StoreRegister(TIM3Clock, 1);
  CompleteClockEnable;
end;

procedure SetField(Address, Shift, Mask, Value: LongWord);
begin
  StoreRegister(Address, (LoadRegister(Address) and not (Mask shl Shift)) or (Value shl Shift));
end;

procedure APCConfigureTimer3Pin(Channel: LongWord);
var GPIO, Clock, Pin: LongWord;
begin
  case Channel of
    1, 2: begin GPIO := GPIOA; Clock := GPIOAClock; Pin := Channel+5 end;
    3: begin GPIO := GPIOB; Clock := GPIOBClock; Pin := 0 end;
  else
    Halt(213);
  end;
  StoreRegister(Clock, 1);
  CompleteClockEnable;
  SetField(GPIO+$04, Pin, 1, 0);    { Push-pull. }
  SetField(GPIO+$08, 2*Pin, 3, 2);  { Fast slew setting. }
  SetField(GPIO+$0C, 2*Pin, 3, 0);  { No pull. }
  SetField(GPIO+$20, 4*Pin, 15, 2); { AFRL AF2. }
  SetField(GPIO, 2*Pin, 3, 2);      { Switch MODER after preparing AFRL. }
end;

end.
