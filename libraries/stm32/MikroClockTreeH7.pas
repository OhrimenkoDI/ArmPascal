unit MikroClockTreeH7;
{$mode objfpc}{$H-}
{$if not (defined(FPC_MCU_STM32H743VI) or defined(FPC_MCU_STM32H723ZG))}
  {$fatal MikroClockTreeH7 requires STM32H743VI or STM32H723ZG}
{$endif}

interface

type
  TH7ClockTree = record
    SysClkHz, CoreHz, AhbHz: LongWord;
    Apb1Hz, Apb2Hz, Apb3Hz, Apb4Hz: LongWord;
  end;

{ Read a stable RCC configuration. ExternalHz is the board's HSE frequency. }
function APCReadH7Clocks(ExternalHz: LongWord; out Clocks: TH7ClockTree): Boolean;

implementation

const
  DomainShift: array[0..15] of Byte = (0,0,0,0,0,0,0,0,1,2,3,4,6,7,8,9);
  ApbShift: array[0..7] of Byte = (0,0,0,0,1,2,3,4);
  HsiHz = 64000000;
  CsiHz = 4000000;
  FractionScale = 8192;
{$if defined(FPC_MCU_STM32H743VI)}
  MaxSystemHz = 480000000;
{$else}
  MaxSystemHz = 550000000;
{$endif}

var
  RccCr: LongWord absolute $58024400;
  RccCfgr: LongWord absolute $58024410;
  RccD1Cfgr: LongWord absolute $58024418;
  RccD2Cfgr: LongWord absolute $5802441C;
  RccD3Cfgr: LongWord absolute $58024420;
  RccPllSelect: LongWord absolute $58024428;
  RccPllConfig: LongWord absolute $5802442C;
  RccPll1Div: LongWord absolute $58024430;
  RccPll1Frac: LongWord absolute $58024434;

function OscillatorHz(Source, ExternalHz: LongWord): LongWord;
begin
  case Source of
    0: Result := HsiHz shr ((RccCr shr 3) and 3);
    1: Result := CsiHz;
    2: Result := ExternalHz;
    else Result := 0;
  end;
end;

function Pll1Hz(ExternalHz: LongWord): LongWord;
var
  Selection, Config, Dividers, SourceHz, M, N, P, Fraction: LongWord;
  Rate: QWord;
begin
  Result := 0;
  Selection := RccPllSelect;
  M := (Selection shr 4) and $3F;
  SourceHz := OscillatorHz(Selection and 3, ExternalHz);
  if (M = 0) or (SourceHz = 0) then Exit;

  Config := RccPllConfig;
  Dividers := RccPll1Div;
  N := (Dividers and $1FF) + 1;
  P := ((Dividers shr 9) and $7F) + 1;
  Fraction := 0;
  if (Config and 1) <> 0 then Fraction := (RccPll1Frac shr 3) and $1FFF;
  Rate := (QWord(SourceHz) * (N * FractionScale + Fraction)) div (M * P * FractionScale);
  if Rate <= High(LongWord) then Result := LongWord(Rate);
end;

function APCReadH7Clocks(ExternalHz: LongWord; out Clocks: TH7ClockTree): Boolean;
var
  Selection, SysClk, D1, D2, D3: LongWord;
begin
  Clocks := Default(TH7ClockTree);
  Result := False;
  Selection := (RccCfgr shr 3) and 7;
  if Selection = 3 then SysClk := Pll1Hz(ExternalHz)
  else SysClk := OscillatorHz(Selection, ExternalHz);
  if (SysClk = 0) or (SysClk > MaxSystemHz) then Exit;

  D1 := RccD1Cfgr;
  D2 := RccD2Cfgr;
  D3 := RccD3Cfgr;
  if ((RccCfgr shr 3) and 7) <> Selection then Exit;
  Clocks.SysClkHz := SysClk;
  Clocks.CoreHz := SysClk shr DomainShift[(D1 shr 8) and $F];
  Clocks.AhbHz := Clocks.CoreHz shr DomainShift[D1 and $F];
  Clocks.Apb1Hz := Clocks.AhbHz shr ApbShift[(D2 shr 4) and 7];
  Clocks.Apb2Hz := Clocks.AhbHz shr ApbShift[(D2 shr 8) and 7];
  Clocks.Apb3Hz := Clocks.AhbHz shr ApbShift[(D1 shr 4) and 7];
  Clocks.Apb4Hz := Clocks.AhbHz shr ApbShift[(D3 shr 4) and 7];
  Result := True;
end;

end.
