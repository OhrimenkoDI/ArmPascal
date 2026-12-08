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
  Demcr = $E000EDFC;
  DwtControl = $E0001000;
  DwtCycleCount = $E0001004;
  TraceEnable = $01000000;
  NoCycleCounter = $02000000;
  CycleCounterEnable = 1;

function LoadRegister(Address: LongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

procedure StoreRegister(Address, Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

procedure CompleteDWTEnable; assembler; nostackframe;
asm
  dsb
end;

procedure WaitCycles(Required: LongWord);
var Start, Last, Current, Stalled: LongWord;
begin
  Start := LoadRegister(DwtCycleCount);
  Last := Start;
  Stalled := 0;
  repeat
    Current := LoadRegister(DwtCycleCount);
    if Current = Last then begin
      Inc(Stalled);
      if Stalled = 32 then Halt(219);
    end else begin
      Last := Current;
      Stalled := 0;
    end;
  until LongWord(Current-Start) >= Required;
end;

procedure Delay_ms(Milliseconds: Int64);
var AhbHz, Apb2Hz, Control, Remaining, WholeCycles, PartialCycles: LongWord;
begin
  if (Milliseconds < 0) or (Milliseconds > High(LongWord)) then Halt(219);
  if Milliseconds = 0 then Exit;
  APCReadF401Clock(AhbHz, Apb2Hz);
  if AhbHz = 0 then Halt(219);
  Control := LoadRegister(Demcr);
  if Control and TraceEnable = 0 then begin
    StoreRegister(Demcr, Control or TraceEnable);
    CompleteDWTEnable;
  end;
  Control := LoadRegister(DwtControl);
  if Control and NoCycleCounter <> 0 then Halt(219);
  if Control and CycleCounterEnable = 0 then begin
    StoreRegister(DwtControl, Control or CycleCounterEnable);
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
