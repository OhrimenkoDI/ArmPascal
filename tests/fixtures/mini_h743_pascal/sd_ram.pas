unit sd_ram;
{$mode objfpc}{$H-}

interface

procedure ProbeSD(OutWords: PLongWord); cdecl;

implementation

uses weact_sdmmc1;

const RCC = $58024400;
var
  Original: TSDSector absolute $24060080;
  Pattern: TSDSector absolute $24060280;
  ReadBack: TSDSector absolute $24060480;
  Card: TSDCard absolute $24060010;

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

function Same(constref A, B: TSDSector): Boolean;
var I: LongWord;
begin
  for I := 0 to 511 do if A[I] <> B[I] then Exit(False);
  Result := True;
end;

procedure ProbeSD(OutWords: PLongWord); cdecl; public name 'ProbeSD';
var
  I, LBA: LongWord;
begin
  for I := 0 to 415 do OutWords[I] := 0;
  OutWords[1] := 1;
  OutWords[2] := Rd(RCC);
  if not Clock48 then Exit;
  OutWords[1] := 2;
  if not SDStart(Card, 48000000, True) then Exit;
  OutWords[1] := 3;
  LBA := Card.Sectors-1;
  OutWords[3] := LBA;
  if not SDRead(Card, LBA, Original) then Exit;
  OutWords[1] := 4;
  if not SDRead(Card, LBA, ReadBack) or not Same(Original, ReadBack) then Exit;
  if SDRead(Card, Card.Sectors, ReadBack) then Exit;
  OutWords[1] := 5;
  {$ifdef WRITE_TEST}
  {$I identity.inc}
  for I := 0 to 511 do Pattern[I] := Original[I] xor Byte((I*73+17) or 1);
  OutWords[1] := 6;
  if SDWrite(Card, LBA, Pattern) then
    if SDRead(Card, LBA, ReadBack) and Same(Pattern, ReadBack) then OutWords[20] := 1;
  OutWords[1] := 7;
  if not SDWrite(Card, LBA, Original) then Exit;
  OutWords[1] := 8;
  if not SDRead(Card, LBA, ReadBack) or not Same(Original, ReadBack) then Exit;
  OutWords[21] := 1;
  if OutWords[20] = 0 then Exit;
  {$endif}
  OutWords[1] := 0;
  OutWords[0] := $53443034;
end;

end.
