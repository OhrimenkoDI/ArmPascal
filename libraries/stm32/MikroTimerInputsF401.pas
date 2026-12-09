unit MikroTimerInputsF401;
{$mode objfpc}{$H-}{$B-}
{$if not (defined(FPC_MCU_STM32F401CC) or defined(FPC_MCU_STM32F401RC) or defined(FPC_MCU_STM32F401RE))}
  {$fatal MikroTimerInputsF401 requires an STM32F401CC/RC/RE target}
{$endif}

interface

{ Exclusive input-counter mode on PA8/TIM1 and PA0/TIM5. }
procedure APCInitExternalPulseInputs;
function APCReadTimer1Count: Word;
function APCReadTimer5Count: LongWord;

implementation

const
  TIM1 = $40010000;
  TIM5 = $40000C00;
  CR2 = $04;
  SMCR = $08;
  SR = $10;
  EGR = $14;
  CCMR1 = $18;
  CNT = $24;
  PSC = $28;
  ARR = $2C;
  RCR = $30;

var
  GpioAClock: LongWord absolute $42470600;  { RCC_AHB1ENR bit 0. }
  Tim1Clock: LongWord absolute $42470880;   { RCC_APB2ENR bit 0. }
  Tim5Clock: LongWord absolute $4247080C;   { RCC_APB1ENR bit 3. }
  GpioAMode: LongWord absolute $40020000;
  GpioAOutputType: LongWord absolute $40020004;
  GpioASpeed: LongWord absolute $40020008;
  GpioAPull: LongWord absolute $4002000C;
  GpioAAlternateLow: LongWord absolute $40020020;
  GpioAAlternateHigh: LongWord absolute $40020024;
  Tim1Control: LongWord absolute $40010000;
  Tim1InterruptEnable: LongWord absolute $4001000C;
  Tim1CaptureEnable: LongWord absolute $40010020;
  Tim1BreakControl: LongWord absolute $40010044;
  Tim5Control: LongWord absolute $40000C00;
  Tim5InterruptEnable: LongWord absolute $40000C0C;
  Tim5CaptureEnable: LongWord absolute $40000C20;
  Tim5Counter: LongWord absolute $40000C24;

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

procedure ConfigureStoppedTimer(Base: LongWord);
var Attempt: LongWord;
begin
  StoreRegister(Base+CR2, 0);
  StoreRegister(Base+SMCR, $57); { TI1FP1, external clock mode 1. }
  StoreRegister(Base+CCMR1, $201); { IC1 and IC2 from TI1, no input filter. }
  StoreRegister(Base+CNT, 0);
  StoreRegister(Base+PSC, 0);
  StoreRegister(Base+ARR, $FFFF); { Use the same input-counter period on TIM1 and TIM5. }
  if Base = TIM1 then StoreRegister(Base+RCR, 0);
  StoreRegister(Base+SR, 0);
  StoreRegister(Base+EGR, 1); { UG loads the buffered prescaler before the first edge. }
  for Attempt := 1 to 32 do
    if LoadRegister(Base+SR) and 1 <> 0 then begin
      StoreRegister(Base+SR, 0);
      Exit;
    end;
  Halt(211);
end;

procedure APCInitExternalPulseInputs;
begin
  GpioAClock := 1;
  Tim1Clock := 1;
  Tim5Clock := 1;
  CompleteClockEnable;
  if (Tim1InterruptEnable <> 0) or (Tim1CaptureEnable <> 0) then Halt(211);
  if (Tim5InterruptEnable <> 0) or (Tim5CaptureEnable <> 0) then Halt(211);
  if Tim1BreakControl and $8000 <> 0 then Halt(211);
  Tim1Control := 0;
  Tim5Control := 0;
  ConfigureStoppedTimer(TIM1);
  ConfigureStoppedTimer(TIM5);

  GpioAOutputType := GpioAOutputType and not LongWord($101);
  GpioASpeed := (GpioASpeed and not LongWord($30003)) or $20002;
  GpioAPull := GpioAPull and not LongWord($30003);
  GpioAAlternateLow := (GpioAAlternateLow and not LongWord($F)) or 2;  { PA0 AF2, TIM5_CH1. }
  GpioAAlternateHigh := (GpioAAlternateHigh and not LongWord($F)) or 1; { PA8 AF1, TIM1_CH1. }
  GpioAMode := (GpioAMode and not LongWord($30003)) or $20002;
  Tim1Control := 1;
  Tim5Control := 1;
end;

function APCReadTimer1Count: Word;
begin
  Result := Word(LoadRegister(TIM1+CNT)); { Keep a 32-bit bus read before narrowing. }
end;

function APCReadTimer5Count: LongWord;
begin
  Result := Tim5Counter;
end;

end.
