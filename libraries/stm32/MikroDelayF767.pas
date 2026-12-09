unit MikroDelayF767;
{$mode objfpc}{$H-}{$B-}{$Q-}
{$if not defined(FPC_MCU_STM32F767ZI)}
  {$fatal MikroDelayF767 requires an STM32F767ZI target}
{$endif}

interface

function Clock_Mhz: LongWord;
procedure APCReadF767Clock(out AhbHz, Apb1Hz, Apb2Hz: LongWord);
procedure Delay_ms(Milliseconds: LongWord);
procedure Delay_1sec;

implementation

const
  RccCfg = $40023808;
  RccPll = $40023804;
  HsiHz = 16000000;
  NucleoHseHz = 8000000;
  AhbShift: array[0..15] of Byte = (0,0,0,0,0,0,0,0,1,2,3,4,6,7,8,9);
  ApbShift: array[0..7] of Byte = (0,0,0,0,1,2,3,4);
  Demcr = $E000EDFC;
  DwtControl = $E0001000;
  DwtCycleCount = $E0001004;
  DwtLockAccess = $E0001FB0;
  DwtLockStatus = $E0001FB4;
  DwtUnlockKey = $C5ACCE55;
  TraceEnable = $01000000;
  NoCycleCounter = $02000000;
  CycleCounterEnable = 1;
  LockImplementedAndLocked = 3;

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

function ReadAhbClock(out Config: LongWord): LongWord;
var Pll, M, N, P, PllInput, InputWhole, InputRemainder, VcoHz, SysClock: LongWord;
begin
  Result := 0;
  Config := LoadRegister(RccCfg);
  case (Config shr 2) and 3 of
    0: SysClock := HsiHz;
    1: SysClock := NucleoHseHz;
    2: begin
      Pll := LoadRegister(RccPll);
      M := Pll and $3F;
      N := (Pll shr 6) and $1FF;
      P := 2 * (((Pll shr 16) and 3) + 1);
      if (M < 2) or (N < 50) or (N > 432) then Exit;
      PllInput := HsiHz;
      if Pll and $00400000 <> 0 then PllInput := NucleoHseHz;
      if (PllInput < 950000 * M) or (PllInput > 2100000 * M) then Exit;
      InputWhole := PllInput div M;
      InputRemainder := PllInput - InputWhole * M;
      VcoHz := InputWhole * N + (InputRemainder * N) div M;
      if (VcoHz < 100000000) or (VcoHz > 432000000) then Exit;
      SysClock := VcoHz div P;
      if (SysClock < 24000000) or (SysClock > 216000000) then Exit;
    end;
  else
    Exit;
  end;
  Result := SysClock shr AhbShift[(Config shr 4) and $F];
end;

procedure APCReadF767Clock(out AhbHz, Apb1Hz, Apb2Hz: LongWord);
var Config: LongWord;
begin
  AhbHz := ReadAhbClock(Config);
  Apb1Hz := AhbHz shr ApbShift[(Config shr 10) and 7];
  Apb2Hz := AhbHz shr ApbShift[(Config shr 13) and 7];
end;

function Clock_Mhz: LongWord;
var Config, AhbHz: LongWord;
begin
  AhbHz := ReadAhbClock(Config);
  if AhbHz = 0 then Halt(219);
  Result := AhbHz div 1000000;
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
  until LongWord(Current - Start) >= Required;
end;

procedure Delay_ms(Milliseconds: LongWord);
var AhbHz, Config, Control, Remaining, WholeCycles, PartialCycles: LongWord;
begin
  if Milliseconds = 0 then Exit;
  AhbHz := ReadAhbClock(Config);
  if AhbHz = 0 then Halt(219);

  Control := LoadRegister(Demcr);
  if Control and TraceEnable = 0 then begin
    StoreRegister(Demcr, Control or TraceEnable);
    CompleteDWTEnable;
  end;
  Control := LoadRegister(DwtControl);
  if Control and NoCycleCounter <> 0 then Halt(219);
  if Control and CycleCounterEnable = 0 then begin
    if LoadRegister(DwtLockStatus) and LockImplementedAndLocked = LockImplementedAndLocked then begin
      StoreRegister(DwtLockAccess, DwtUnlockKey);
      CompleteDWTEnable;
    end;
    StoreRegister(DwtControl, Control or CycleCounterEnable);
    CompleteDWTEnable;
    if LoadRegister(DwtControl) and CycleCounterEnable = 0 then Halt(219);
  end;

  Remaining := Milliseconds;
  while Remaining > 1000 do begin
    WaitCycles(AhbHz);
    Dec(Remaining, 1000);
  end;
  WholeCycles := AhbHz div 1000;
  PartialCycles := (AhbHz - WholeCycles * 1000) * Remaining + 999;
  WaitCycles(WholeCycles * Remaining + PartialCycles div 1000);
end;


procedure Delay_1sec;
begin
  Delay_ms(1000);
end;

end.
