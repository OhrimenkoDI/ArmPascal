unit nor_ro_ram;
{$mode objfpc}{$H-}

interface

procedure ProbeNOR(OutWords: PLongWord); cdecl;
procedure Tick; cdecl;

implementation

uses stm32h7xx_hal, weact_nor_ro;

const RCC = $58024400;
var A,B: TNorBlock;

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

function CheckBlock(Lun: Byte; LBA: LongWord; Dest: PLongWord): Boolean;
var I,H: LongWord;
begin
  Result := False;
  Dest[0] := NorRead(Lun,LBA,A);
  if Dest[0] <> 0 then Exit;
  Dest[1] := NorRead(Lun,LBA,B);
  if Dest[1] <> 0 then Exit;
  H := $811C9DC5;
  for I := 0 to High(A) do
  begin
    if A[I] <> B[I] then Exit;
    H := (H xor LongWord(A[I])) * LongWord(16777619);
  end;
  Dest[2] := H;
  Dest[3] := 1;
  Result := True;
end;

procedure ProbeNOR(OutWords: PLongWord); cdecl; public name 'ProbeNOR';
var
  Lun: Byte;
  I,N: LongWord;
  D: PLongWord;
begin
  for I := 0 to 31 do OutWords[I] := 0;
  OutWords[1] := 1;
  if not Clock48 then Exit;
  OutWords[1] := 2;
  if HAL_Init <> 0 then Exit;
  OutWords[1] := 3;
  for Lun := 0 to 1 do
  begin
    D := @OutWords[4+14*Lun];
    D[0] := NorOpen(Lun);
    D[1] := NorId(Lun);
    N := NorBlocks(Lun);
    D[2] := N;
    if (D[0] <> 0) or (N = 0) then Continue;
    if NorRead(Lun,N,A) = 0 then Exit;
    if NorRead(Lun,$FFFFFFFF,A) = 0 then Exit;
    if not CheckBlock(Lun,0,@D[4]) then Continue;
    if not CheckBlock(Lun,N-1,@D[8]) then Continue;
    D[3] := 1;
  end;
  OutWords[2] := HAL_GetTick;
  OutWords[1] := 0;
  OutWords[0] := $524F3036;
end;

end.
