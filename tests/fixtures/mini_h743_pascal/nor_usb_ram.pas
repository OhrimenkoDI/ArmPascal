unit nor_usb_ram;
{$mode objfpc}{$H-}

interface

procedure ProbeUSB(OutWords: PLongWord); cdecl;
procedure Tick; cdecl;

implementation

uses stm32h7xx_hal, weact_nor_ro, weact_nor_usb;

const RCC = $58024400;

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
      Wr(RCC+$4C, Rd(RCC+$4C) and not $30); { QSPI kernel HCLK }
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
  for I := 0 to 111 do OutWords[I] := 0;
{$endif}
  OutWords[1] := 1;
  if not Clock48 then Exit;
  OutWords[1] := 2;
  if HAL_Init <> 0 then Exit;
  OutWords[1] := 3;
  if NorOpen(0) <> 0 then Exit;
  OutWords[1] := 4;
  if NorOpen(1) <> 0 then Exit;
  OutWords[2] := NorBlocks(0);
{$ifdef USB_RECONNECT}
  OutWords[3] := NorBlocks(1);
  Reconnect(OutWords);
{$else}
  OutWords[78] := NorBlocks(1);
  OutWords[1] := 5;
  if MSCUsbStart <> 0 then Exit;
  Started := HAL_GetTick;
  repeat
    MSCUsbPoll;
    if (LongWord(HAL_GetTick-Started) >= 10000) and
       (MSCUsbStats.Commands = MSCUsbStats.Good+MSCUsbStats.Failed+MSCUsbStats.PhaseErrors) then Break;
  until LongWord(HAL_GetTick-Started) >= 11500;
  OutWords[3] := HAL_GetTick-Started;
  Move(MSCUsbStats, OutWords[4], 47*4);
  Move(MSCUsbStats.Control, OutWords[56], 8*4);
  OutWords[51] := Rd($40080014);
  OutWords[52] := Rd($40080800);
  OutWords[53] := Rd($40080808);
  OutWords[54] := Rd($40080920);
  OutWords[55] := Rd($40080B20);
  Move(MSCUsbStats.PerLun, OutWords[64], SizeOf(MSCUsbStats.PerLun));
  Move(MSCUsbStats.Errors, OutWords[80], SizeOf(MSCUsbStats.Errors));
  MSCUsbStop;

  OutWords[1] := 0;
  OutWords[0] := $55534236;
{$endif}
end;

end.
