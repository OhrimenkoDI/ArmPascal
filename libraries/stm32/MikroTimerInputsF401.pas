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
  GPIOA = $40020000;
  TIM1 = $40010000;
  TIM5 = $40000C00;
  GpioAClock = $42470600;  { RCC_AHB1ENR bit 0. }
  Tim1Clock = $42470880;   { RCC_APB2ENR bit 0. }
  Tim5Clock = $4247080C;   { RCC_APB1ENR bit 3. }
  CR1 = $00;
  CR2 = $04;
  SMCR = $08;
  DIER = $0C;
  SR = $10;
  EGR = $14;
  CCMR1 = $18;
  CCER = $20;
  CNT = $24;
  PSC = $28;
  ARR = $2C;
  RCR = $30;
  BDTR = $44;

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

procedure UpdateField(Address, Mask, Value: LongWord);
begin
  StoreRegister(Address, (LoadRegister(Address) and not Mask) or Value);
end;

procedure CheckDedicatedTimer(Base: LongWord);
begin
  if (LoadRegister(Base+DIER) <> 0) or (LoadRegister(Base+CCER) <> 0) then Halt(211);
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
  StoreRegister(GpioAClock, 1);
  StoreRegister(Tim1Clock, 1);
  StoreRegister(Tim5Clock, 1);
  CompleteClockEnable;
  CheckDedicatedTimer(TIM1);
  CheckDedicatedTimer(TIM5);
  if LoadRegister(TIM1+BDTR) and $8000 <> 0 then Halt(211);
  StoreRegister(TIM1+CR1, 0);
  StoreRegister(TIM5+CR1, 0);
  ConfigureStoppedTimer(TIM1);
  ConfigureStoppedTimer(TIM5);

  UpdateField(GPIOA+$04, $101, 0);
  UpdateField(GPIOA+$08, $30003, $20002);
  UpdateField(GPIOA+$0C, $30003, 0);
  UpdateField(GPIOA+$20, $F, 2); { PA0 AF2, TIM5_CH1. }
  UpdateField(GPIOA+$24, $F, 1); { PA8 AF1, TIM1_CH1. }
  UpdateField(GPIOA, $30003, $20002);
  StoreRegister(TIM1+CR1, 1);
  StoreRegister(TIM5+CR1, 1);
end;

function APCReadTimer1Count: Word;
begin
  Result := Word(LoadRegister(TIM1+CNT));
end;

function APCReadTimer5Count: LongWord;
begin
  Result := LoadRegister(TIM5+CNT);
end;

end.
