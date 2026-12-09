unit MikroDelayF401;
{$mode objfpc}{$H-}{$B-}{$Q-}
{$if not (defined(FPC_MCU_STM32F401CC) or defined(FPC_MCU_STM32F401RC) or defined(FPC_MCU_STM32F401RE))}
  {$fatal MikroDelayF401 requires an STM32F401CC/RC/RE target}
{$endif}

interface

procedure Delay_1ms;
procedure Delay_ms(Milliseconds: Int64);

implementation

uses MikroClockF401;

const
  TraceEnable = $01000000;
  NoCycleCounter = $02000000;
  CycleCounterEnable = 1;

var
  DebugControl: LongWord absolute $E000EDFC;
  CycleControl: LongWord absolute $E0001000;
  CycleCount: LongWord absolute $E0001004;

procedure CompleteDWTEnable; assembler; nostackframe;
asm
  dsb
end;

{ Sample the hardware counter on each pass through the wait loop. }
{$push}
{$optimization nocse}
procedure WaitCycles(Required: LongWord);
var Start, Last, Current, Stalled: LongWord;
begin
  Start := CycleCount;
  Last := Start;
  Stalled := 0;
  repeat
    Current := CycleCount;
    if Current = Last then begin
      Inc(Stalled);
      if Stalled = 32 then Halt(219);
    end else begin
      Last := Current;
      Stalled := 0;
    end;
  until LongWord(Current-Start) >= Required;
end;
{$pop}

procedure Delay_ms(Milliseconds: Int64);
var AhbHz, Apb2Hz, Control, Remaining, WholeCycles, PartialCycles: LongWord;
begin
  if (Milliseconds < 0) or (Milliseconds > High(LongWord)) then Halt(219);
  if Milliseconds = 0 then Exit;
  APCReadF401Clock(AhbHz, Apb2Hz);
  if AhbHz = 0 then Halt(219);
  Control := DebugControl;
  if Control and TraceEnable = 0 then begin
    DebugControl := Control or TraceEnable;
    CompleteDWTEnable;
  end;
  Control := CycleControl;
  if Control and NoCycleCounter <> 0 then Halt(219);
  if Control and CycleCounterEnable = 0 then begin
    CycleControl := Control or CycleCounterEnable;
    CompleteDWTEnable;
  end;
  { Round the decoded rate upward. Keep each interval below a counter wrap. }
  Inc(AhbHz);
  Remaining := LongWord(Milliseconds);
  while Remaining > 1000 do begin
    WaitCycles(AhbHz);
    Dec(Remaining, 1000);
  end;
  WholeCycles := AhbHz div 1000;
  PartialCycles := (AhbHz - WholeCycles * 1000) * Remaining + 999;
  WaitCycles(WholeCycles * Remaining + PartialCycles div 1000);
end;

procedure Delay_1ms;
begin
  Delay_ms(1);
end;

end.
