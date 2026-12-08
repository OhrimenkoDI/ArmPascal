unit MikroTimerTickF401;
{$mode objfpc}{$H-}{$B-}
{$if not (defined(FPC_MCU_STM32F401CC) or defined(FPC_MCU_STM32F401RC) or defined(FPC_MCU_STM32F401RE))}
  {$fatal MikroTimerTickF401 requires an STM32F401CC/RC/RE target}
{$endif}

interface

procedure APCInitF401Timer2Tick;
function APCF401Timer2HasUpdate: Boolean;
procedure APCClearF401Timer2Update;

implementation

uses MikroNVICF401;

const
  TIM2 = $40000000;
  CR1 = TIM2;
  SMCR = TIM2+$08;
  DIER = TIM2+$0C;
  SR = TIM2+$10;
  EGR = TIM2+$14;
  CCER = TIM2+$20;
  CNT = TIM2+$24;
  PSC = TIM2+$28;
  ARR = TIM2+$2C;
  CCR1 = TIM2+$34;
  TIM2Clock = $42470800;
  OtherStatus = $1E5E; { CC1IF..CC4IF, TIF and CC1OF..CC4OF. }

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

function APCF401Timer2HasUpdate: Boolean;
begin
  Result := LoadRegister(SR) and 1 <> 0;
end;

procedure APCClearF401Timer2Update;
begin
  StoreRegister(SR, OtherStatus); { rc_w0: do not clear asynchronous capture/trigger flags. }
end;

procedure APCInitF401Timer2Tick;
var Attempt: LongWord;
begin
  StoreRegister(TIM2Clock, 1);
  CompleteClockEnable;
  if (LoadRegister(CCER) <> 0) or (LoadRegister(SMCR) <> 0) or
     (LoadRegister(DIER) and not LongWord(1) <> 0) then Halt(218);
  StoreRegister(CR1, $80); { ARPE, internal up-counter, stopped. }
  StoreRegister(DIER, 0);
  StoreRegister(CNT, 0);
  StoreRegister(PSC, 83);
  StoreRegister(ARR, 20000);
  StoreRegister(CCR1, 0);
  APCClearF401Timer2Update;
  StoreRegister(EGR, 1); { Load PSC and ARR before the first tick. }
  for Attempt := 1 to 32 do
    if APCF401Timer2HasUpdate then begin
      APCClearF401Timer2Update;
      NVIC_IntEnable(IVT_INT_TIM2);
      StoreRegister(DIER, 1);
      StoreRegister(CR1, $81);
      Exit;
    end;
  Halt(218);
end;

end.
