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
  OtherStatus = $1E5E; { CC1IF..CC4IF, TIF and CC1OF..CC4OF. }

var
  TimerControl: LongWord absolute $40000000;
  SlaveMode: LongWord absolute $40000008;
  InterruptEnable: LongWord absolute $4000000C;
  TimerStatus: LongWord absolute $40000010;
  EventGeneration: LongWord absolute $40000014;
  CaptureEnable: LongWord absolute $40000020;
  Counter: LongWord absolute $40000024;
  Prescaler: LongWord absolute $40000028;
  AutoReload: LongWord absolute $4000002C;
  Capture1: LongWord absolute $40000034;
  TimerClock: LongWord absolute $42470800; { RCC_APB1ENR bit 0. }

procedure CompleteClockEnable; assembler; nostackframe;
asm
  dsb
end;

function APCF401Timer2HasUpdate: Boolean;
begin
  Result := TimerStatus and 1 <> 0;
end;

procedure APCClearF401Timer2Update;
begin
  TimerStatus := OtherStatus; { rc_w0: do not clear asynchronous capture/trigger flags. }
end;

procedure APCInitF401Timer2Tick;
var Attempt: LongWord;
begin
  TimerClock := 1;
  CompleteClockEnable;
  if (CaptureEnable <> 0) or (SlaveMode <> 0) or
     (InterruptEnable and not LongWord(1) <> 0) then Halt(218);
  TimerControl := $80; { ARPE, internal up-counter, stopped. }
  InterruptEnable := 0;
  Counter := 0;
  Prescaler := 83;
  AutoReload := 20000;
  Capture1 := 0;
  APCClearF401Timer2Update;
  EventGeneration := 1; { Load PSC and ARR before the first tick. }
  for Attempt := 1 to 32 do
    if TimerStatus and 1 <> 0 then begin
      APCClearF401Timer2Update;
      NVIC_IntEnable(IVT_INT_TIM2);
      InterruptEnable := 1;
      TimerControl := $81;
      Exit;
    end;
  Halt(218);
end;

end.
