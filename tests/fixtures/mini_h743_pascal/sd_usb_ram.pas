unit sd_usb_ram;
{$mode objfpc}{$H-}

interface

procedure ProbeUSB(OutWords: PLongWord); cdecl;
procedure Tick; cdecl;

implementation

uses {$ifdef SD_USB_TIMING}sd_usb_timing,{$endif} stm32h7xx_hal, weact_sdmmc1, weact_sd_storage, weact_sd_usb;

const RCC = $58024400;
var Card: TSDCard;

function Rd(A: LongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

procedure Wr(A, V: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

function Clock48: Boolean;
var
  I: LongWord;
begin
  Result := False;
  { From reset, keep the core on HSI64. PLL1Q = 64/16*96/8 MHz. }
  if (Rd(RCC) and $3F00001C) <> 4 then Exit;
  Wr(RCC+$28, (Rd(RCC+$28) and not $3F3) or $100);
  Wr(RCC+$2C, (Rd(RCC+$2C) and not $F) or $20008);
  Wr(RCC+$30, $0107025F);
  Wr(RCC, Rd(RCC) or $1000000);
  for I := 1 to 200000 do
    if (Rd(RCC) and $2000000) <> 0 then
    begin
      Wr(RCC+$4C, Rd(RCC+$4C) and not $10000);
      Exit(True);
    end;
end;

procedure Tick; cdecl; public name 'Tick';
begin
  HAL_IncTick;
end;

{$ifdef USB_RECONNECT}
{$I usb_reconnect.inc}
{$endif}

procedure ProbeUSB(OutWords: PLongWord); cdecl; public name 'ProbeUSB';
var I: LongWord;
{$ifndef USB_RECONNECT}
    Started: LongWord;
{$endif}
begin
{$ifdef USB_RECONNECT}
  for I := 0 to 215 do OutWords[I] := 0;
{$else}
  for I := 0 to 63 do OutWords[I] := 0;
{$endif}
  OutWords[1] := 1;
  if not Clock48 then Exit;
  OutWords[1] := 2;
  if not SDStart(Card, 48000000, True) then Exit;
  OutWords[2] := Card.Sectors;
  OutWords[1] := 3;
  if not SDAttach(Card, False) then Exit;
  OutWords[1] := 4;
  if HAL_Init <> 0 then Exit;
{$ifdef USB_RECONNECT}
  {$ifdef SD_USB_TIMING}TimingEnable;{$endif}
  Reconnect(OutWords);
  {$ifdef SD_USB_TIMING}TimingDisable;{$endif}
  SDDetach;
{$else}
  OutWords[1] := 5;
  if SDUsbStart <> 0 then Exit;
  Started := HAL_GetTick;
  repeat
    SDUsbPoll;
    if (LongWord(HAL_GetTick-Started) >= 10000) and
       (SDUsbStats.Commands = SDUsbStats.Good+SDUsbStats.Failed+SDUsbStats.PhaseErrors) then Break;
  until LongWord(HAL_GetTick-Started) >= 11500;
  OutWords[3] := HAL_GetTick-Started;
  Move(SDUsbStats, OutWords[4], 47*4);
  Move(SDUsbStats.Control, OutWords[56], 8*4);
  OutWords[51] := Rd($40080014);
  OutWords[52] := Rd($40080800);
  OutWords[53] := Rd($40080808);
  OutWords[54] := Rd($40080920);
  OutWords[55] := Rd($40080B20);
  SDUsbStop;
  SDDetach;
  OutWords[1] := 0;
  OutWords[0] := $55534234;
{$endif}
end;

end.
