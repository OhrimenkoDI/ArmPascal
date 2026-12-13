{ WeAct Mini H743/H750. Read-only SDHC with USB FS mass storage.
  Reset clock HSI64, caches off for SDMMC1 IDMA. No Ethernet pin changes. }
program main;
{$mode objfpc}{$H-}

uses stm32h7xx_hal, stm32h7xx_it, weact_sdmmc1, weact_sd_storage, weact_sd_usb;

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

begin
  if not Clock48 then Halt(1);
  if not SDStart(Card, 48000000, True) then Halt(2);
  if not SDAttach(Card, False) then Halt(3);
  if HAL_Init <> 0 then Halt(4);
  if SDUsbStart <> 0 then Halt(5);
  while True do SDUsbPoll;
end.
