unit MikroClockHse25H743;
{$mode objfpc}{$H-}
{$if not defined(FPC_MCU_STM32H743VI)}
  {$fatal MikroClockHse25H743 requires STM32H743VI}
{$endif}

interface

{ Boot configuration for boards clocked by a 25 MHz crystal. }
function APCStartH743Hse25(CoreHz: LongWord; SdmmcUsesPll2: Boolean): Boolean;

implementation

uses MikroClockTreeH7;

const
  HseHz = 25000000;
  PollLimit = 65536;
  HsiOn = 1;
  HsiReady = 1 shl 2;
  HseOn = 1 shl 16;
  HseReady = 1 shl 17;
  HseBypass = 1 shl 18;
  Pll1On = 1 shl 24;
  Pll1Ready = 1 shl 25;
  Pll2On = 1 shl 26;
  Pll2Ready = 1 shl 27;
  Pll3Active = (1 shl 28) or (1 shl 29);
  SwitchMask = 7;
  SystemStatusMask = 7 shl 3;
  SelectPll1 = 3;
  ActivePll1 = SelectPll1 shl 3;
  VoltageScaleMask = 3 shl 14;
  VoltageScale1 = 3 shl 14;
  VoltageReady = 1 shl 13;
  FlashTimingMask = $3F;
  FlashTiming = $24;
  D1Dividers = $00000F7F;
  D2Dividers = $00000770;
  D3Dividers = $00000070;
  HclkDiv2Apb3Div2 = $48;
  Apb1Apb2Div2 = $440;
  Apb4Div2 = $40;
  Pll1SourceAndM = $000003F3;
  Pll2M = $0003F000;
  HsePllSource = 2;
  DivM1 = 5 shl 4;
  DivM2 = 5 shl 12;
  Pll1Flags = $0007000F;
  Pll2Flags = $003800F0;
  Pll1Wide4To8P = (1 shl 16) or (2 shl 2);
  Pll2Wide4To8R = (1 shl 21) or (2 shl 6);
  Q2R2 = (1 shl 16) or (1 shl 24);
  Pll1Div400 = (80 - 1) or Q2R2;
  Pll1Div240 = (96 - 1) or (1 shl 9) or Q2R2;
  Pll2Div50 = (80 - 1) or (1 shl 9) or (1 shl 16) or (7 shl 24);
  SdmmcPll2R = 1 shl 16;

var
  RccCr: LongWord absolute $58024400;
  RccCfgr: LongWord absolute $58024410;
  RccD1Cfgr: LongWord absolute $58024418;
  RccD2Cfgr: LongWord absolute $5802441C;
  RccD3Cfgr: LongWord absolute $58024420;
  RccPllSelect: LongWord absolute $58024428;
  RccPllConfig: LongWord absolute $5802442C;
  RccPll1Div: LongWord absolute $58024430;
  RccPll2Div: LongWord absolute $58024438;
  RccD1Ccipr: LongWord absolute $5802444C;
  PwrD3Cr: LongWord absolute $58024818;
  FlashAcr: LongWord absolute $52002000;

function LoadRegister(Address: PtrUInt): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

function WaitBits(RegisterAddress: PtrUInt; Mask, Expected: LongWord): Boolean;
var I: LongWord;
begin
  for I := 1 to PollLimit do
    if (LoadRegister(RegisterAddress) and Mask) = Expected then Exit(True);
  Result := False;
end;

procedure ClockBarrier; assembler; nostackframe;
asm
  dsb
  isb
end;

function APCStartH743Hse25(CoreHz: LongWord; SdmmcUsesPll2: Boolean): Boolean;
var
  Control, PllEnableBits, PllReadyBits, SelectMask, SelectValue, FlagMask, FlagValue, Divider: LongWord;
  Rates: TH7ClockTree;
begin
  Result := False;
  case CoreHz of
    240000000: Divider := Pll1Div240;
    400000000: Divider := Pll1Div400;
    else Exit;
  end;

  Control := RccCr;
  if (Control and (HseBypass or Pll3Active)) <> 0 then Exit;
  if not SdmmcUsesPll2 and ((Control and (Pll2On or Pll2Ready)) <> 0) then Exit;

  RccCr := Control or HsiOn;
  if not WaitBits(PtrUInt(@RccCr), HsiReady, HsiReady) then Exit;
  RccCfgr := RccCfgr and not SwitchMask;
  if not WaitBits(PtrUInt(@RccCfgr), SystemStatusMask, 0) then Exit;
  ClockBarrier;

  PllEnableBits := Pll1On;
  PllReadyBits := Pll1Ready;
  SelectMask := Pll1SourceAndM;
  SelectValue := HsePllSource or DivM1;
  FlagMask := Pll1Flags;
  FlagValue := Pll1Wide4To8P;
  if SdmmcUsesPll2 then
  begin
    PllEnableBits := PllEnableBits or Pll2On;
    PllReadyBits := PllReadyBits or Pll2Ready;
    SelectMask := SelectMask or Pll2M;
    SelectValue := SelectValue or DivM2;
    FlagMask := FlagMask or Pll2Flags;
    FlagValue := FlagValue or Pll2Wide4To8R;
  end;
  RccCr := RccCr and not PllEnableBits;
  if not WaitBits(PtrUInt(@RccCr), PllReadyBits, 0) then Exit;

  PwrD3Cr := (PwrD3Cr and not VoltageScaleMask) or VoltageScale1;
  if not WaitBits(PtrUInt(@PwrD3Cr), VoltageScaleMask or VoltageReady, VoltageScale1 or VoltageReady) then Exit;
  FlashAcr := (FlashAcr and not FlashTimingMask) or FlashTiming;
  if not WaitBits(PtrUInt(@FlashAcr), FlashTimingMask, FlashTiming) then Exit;
  RccD1Cfgr := (RccD1Cfgr and not D1Dividers) or HclkDiv2Apb3Div2;
  RccD2Cfgr := (RccD2Cfgr and not D2Dividers) or Apb1Apb2Div2;
  RccD3Cfgr := (RccD3Cfgr and not D3Dividers) or Apb4Div2;

  RccCr := RccCr or HseOn;
  if not WaitBits(PtrUInt(@RccCr), HseReady, HseReady) then Exit;
  RccPllSelect := (RccPllSelect and not SelectMask) or SelectValue;
  RccPllConfig := (RccPllConfig and not FlagMask) or FlagValue;
  RccPll1Div := Divider;
  if SdmmcUsesPll2 then RccPll2Div := Pll2Div50;
  RccCr := RccCr or PllEnableBits;
  if not WaitBits(PtrUInt(@RccCr), PllReadyBits, PllReadyBits) then Exit;

  RccCfgr := (RccCfgr and not SwitchMask) or SelectPll1;
  if not WaitBits(PtrUInt(@RccCfgr), SystemStatusMask, ActivePll1) then Exit;
  ClockBarrier;
  if SdmmcUsesPll2 then RccD1Ccipr := RccD1Ccipr or SdmmcPll2R;

  Result := APCReadH7Clocks(HseHz, Rates) and (Rates.CoreHz = CoreHz)
    and (Rates.AhbHz = CoreHz div 2)
    and (Rates.Apb1Hz = CoreHz div 4) and (Rates.Apb2Hz = CoreHz div 4)
    and (Rates.Apb3Hz = CoreHz div 4) and (Rates.Apb4Hz = CoreHz div 4);
end;

end.
