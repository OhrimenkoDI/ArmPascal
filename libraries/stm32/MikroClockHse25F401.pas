unit MikroClockHse25F401;
{$mode objfpc}{$H-}{$B-}
{$if not (defined(FPC_MCU_STM32F401CC) or defined(FPC_MCU_STM32F401RC) or defined(FPC_MCU_STM32F401RE))}
  {$fatal MikroClockHse25F401 requires an STM32F401CC/RC/RE target}
{$endif}

interface

implementation

uses MikroClockF401;

const
  RccCr = $40023800;
  RccPll = $40023804;
  RccCfg = $40023808;
  RccApb1En = $40023840;
  PwrCr = $40007000;
  PwrCsr = $40007004;
  FlashAcr = $40023C00;

  HsiOnReady = $00000003;
  HseOn = $00010000;
  HseReady = $00020000;
  PllOn = $01000000;
  PllReady = $02000000;
  ExternalAndPllControl = $0F0F0000; { HSE, bypass, CSS, main PLL and PLLI2S. }
  PwrEnable = $10000000;
  VoltageScaleMask = $0000C000;
  VoltageScale2 = $00008000;
  VoltageScaleReady = $00004000;
  FlashLatencyMask = $00000007;
  FlashPrefetch = $00000100;
  FlashWaitStates = 5; { At 84 MHz, sufficient for every specified VDD range. }

  PllFields = $0F437FFF;
  PllAt84MHz = (7 shl 24) or (1 shl 22) or (1 shl 16) or (336 shl 6) or 25;
  SystemSwitch = $00000003;
  SystemStatus = $0000000C;
  BusPrescalers = $0000FCF0;
  Apb1DivideBy2 = $00001000;
  SelectPll = 2;
  ActivePll = 8;
  HseFrequency = 25000000;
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
  if (Control and (HsiOnReady or ExternalAndPllControl) <> HsiOnReady) or
     (Config and (SystemSwitch or SystemStatus) <> 0) then Halt(219);

  Gate := LoadRegister(RccApb1En);
  StoreRegister(RccApb1En, Gate or PwrEnable);
  WaitFor(RccApb1En, PwrEnable, PwrEnable);
  Voltage := LoadRegister(PwrCr);
  StoreRegister(PwrCr, (Voltage and not VoltageScaleMask) or VoltageScale2);
  WaitFor(PwrCr, VoltageScaleMask, VoltageScale2);

  Latency := LoadRegister(FlashAcr);
  StoreRegister(FlashAcr, (Latency and not (FlashLatencyMask or FlashPrefetch)) or FlashWaitStates);
  WaitFor(FlashAcr, FlashLatencyMask or FlashPrefetch, FlashWaitStates);

  Config := (Config and not BusPrescalers) or Apb1DivideBy2;
  StoreRegister(RccCfg, Config);
  WaitFor(RccCfg, BusPrescalers, Apb1DivideBy2);
  Pll := LoadRegister(RccPll);
  StoreRegister(RccPll, (Pll and not PllFields) or PllAt84MHz);
  WaitFor(RccPll, PllFields, PllAt84MHz);

  StoreRegister(RccCr, Control or HseOn);
  WaitFor(RccCr, HseReady, HseReady);
  StoreRegister(RccCr, Control or HseOn or PllOn);
  WaitFor(RccCr, PllReady, PllReady);
  WaitFor(PwrCsr, VoltageScaleReady, VoltageScaleReady);

  StoreRegister(RccCfg, Config or SelectPll);
  WaitFor(RccCfg, SystemStatus or BusPrescalers, ActivePll or Apb1DivideBy2);
  CompleteSwitch;
  APCSetF401HseFrequency(HseFrequency);
end;

initialization
  StartSystemClock;
end.
