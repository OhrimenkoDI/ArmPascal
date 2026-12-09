unit MikroClockHse8F767;
{$mode objfpc}{$H-}{$B-}
{$if not defined(FPC_MCU_STM32F767ZI)}
  {$fatal MikroClockHse8F767 requires an STM32F767ZI target}
{$endif}

interface

implementation

const
  RccCr = $40023800;
  RccPll = $40023804;
  RccCfg = $40023808;
  RccApb1En = $40023840;
  PwrCr1 = $40007000;
  PwrCsr1 = $40007004;
  FlashAcr = $40023C00;

  HsiOnReady = $00000003;
  HseOn = $00010000;
  HseReady = $00020000;
  HseBypass = $00040000;
  PllOn = $01000000;
  PllReady = $02000000;
  { Software reset may retain HSE bypass with both clocks stopped. }
  ExternalAndPllStatus = $3F0F0000 and not HseBypass;
  PwrEnable = $10000000;
  VoltageScaleMask = $0000C000;
  VoltageScale1 = $0000C000;
  VoltageScaleReady = $00004000;
  OverdriveEnable = $00010000;
  OverdriveSwitch = $00020000;
  OverdriveReady = $00010000;
  OverdriveSwitchReady = $00020000;
  FlashLatencyMask = $0000000F;
  FlashWaitStates = 7;
  FlashPrefetch = $00000100;

  PllFields = $0F437FFF;
  PllAt216MHz = (9 shl 24) or (1 shl 22) or (216 shl 6) or 4;
  SystemSwitch = $00000003;
  SystemStatus = $0000000C;
  BusPrescalers = $0000FCF0;
  ApbDividers = $00009400; { AHB /1, APB1 /4, APB2 /2. }
  SelectPll = 2;
  ActivePll = 8;
  PollLimit = 262144;

function LoadRegister(Address: LongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

procedure StoreRegister(Address, Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

procedure WaitFor(Address, Mask, Expected: LongWord);
var Retries: LongWord;
begin
  for Retries := 1 to PollLimit do
    if LoadRegister(Address) and Mask = Expected then Exit;
  Halt(219);
end;

procedure CompleteSwitch; assembler; nostackframe;
asm
  dsb
  isb
end;

procedure StartSystemClock;
var Control, Config, Latency, Pll, Gate, Voltage: LongWord;
begin
  Control := LoadRegister(RccCr);
  Config := LoadRegister(RccCfg);
  if (Control and (HsiOnReady or ExternalAndPllStatus) <> HsiOnReady) or
     (Config and (SystemSwitch or SystemStatus) <> 0) then Halt(219);

  Gate := LoadRegister(RccApb1En);
  StoreRegister(RccApb1En, Gate or PwrEnable);
  WaitFor(RccApb1En, PwrEnable, PwrEnable);
  Voltage := LoadRegister(PwrCr1);
  Voltage := (Voltage and not VoltageScaleMask) or VoltageScale1;
  StoreRegister(PwrCr1, Voltage);
  WaitFor(PwrCr1, VoltageScaleMask, VoltageScale1);

  Control := Control or HseBypass;
  StoreRegister(RccCr, Control);
  WaitFor(RccCr, HseBypass, HseBypass);
  Control := Control or HseOn;
  StoreRegister(RccCr, Control);
  WaitFor(RccCr, HseReady, HseReady);

  Pll := LoadRegister(RccPll);
  StoreRegister(RccPll, (Pll and not PllFields) or PllAt216MHz);
  WaitFor(RccPll, PllFields, PllAt216MHz);
  StoreRegister(RccCr, Control or PllOn);
  Voltage := Voltage or OverdriveEnable;
  StoreRegister(PwrCr1, Voltage);
  WaitFor(PwrCsr1, OverdriveReady, OverdriveReady);
  Voltage := Voltage or OverdriveSwitch;
  StoreRegister(PwrCr1, Voltage);
  WaitFor(PwrCsr1, OverdriveSwitchReady, OverdriveSwitchReady);

  Latency := LoadRegister(FlashAcr);
  StoreRegister(FlashAcr, (Latency and not FlashLatencyMask) or FlashWaitStates or FlashPrefetch);
  WaitFor(FlashAcr, FlashLatencyMask or FlashPrefetch, FlashWaitStates or FlashPrefetch);
  Config := (Config and not BusPrescalers) or ApbDividers;
  StoreRegister(RccCfg, Config);
  WaitFor(RccCfg, BusPrescalers, ApbDividers);
  WaitFor(PwrCsr1, VoltageScaleReady, VoltageScaleReady);
  WaitFor(RccCr, PllReady, PllReady);

  StoreRegister(RccCfg, Config or SelectPll);
  WaitFor(RccCfg, SystemStatus or BusPrescalers, ActivePll or ApbDividers);
  CompleteSwitch;
end;

initialization
  StartSystemClock;
end.
