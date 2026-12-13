unit sd_session_ram;
{$mode objfpc}{$H-}

interface

procedure ProbeSD(OutWords: PLongWord); cdecl;

implementation

uses weact_sdmmc1, weact_sd_session, weact_sd_storage, weact_msc_scsi, stm32h7xx_hal_def;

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

function BeginCdb(var S: TMSCSession; Op: Byte; Address: LongWord; Count: Word): Boolean;
var
  C: TScsiCdb;
  I: LongWord;
begin
  for I := 0 to High(C) do C[I] := 0;
  C[0] := Op;
  if Op in [$03, $12] then
  begin
    C[4] := Byte(Count);
    Exit(SessionBegin(S, 0, 6, C));
  end;
  C[2] := Byte(Address shr 24);
  C[3] := Byte(Address shr 16);
  C[4] := Byte(Address shr 8);
  C[5] := Byte(Address);
  C[7] := Byte(Count shr 8);
  C[8] := Byte(Count);
  Result := SessionBegin(S, 0, 10, C);
end;

function Fetch(var S: TMSCSession; Address: LongWord; var Data: TSDSector): Boolean;
var N: LongWord;
begin
  Result := False;
  if not BeginCdb(S, $28, Address, 1) then Exit;
  if (S.Plan.Bytes <> 512) or (S.Plan.LBA <> Address) then Exit;
  if (SessionIn(S, Data, N) <> HAL_OK) or (N <> 512) then Exit;
  Result := SessionAck(S) and (S.Plan.Action = scComplete);
end;

{$ifdef WRITE_TEST}
function Store(var S: TMSCSession; Address: LongWord; constref Data: TSDSector): Boolean;
begin
  Result := False;
  if not BeginCdb(S, $2A, Address, 1) then Exit;
  if (S.Plan.Bytes <> 512) or (S.Plan.LBA <> Address) then Exit;
  if SessionOut(S, Data, 511) <> HAL_ERROR then Exit;
  if SessionOut(S, Data, 4096) <> HAL_ERROR then Exit;
  Result := (SessionOut(S, Data, 512) = HAL_OK) and (S.Plan.Action = scComplete);
end;
{$endif}

procedure ProbeSD(OutWords: PLongWord); cdecl; public name 'ProbeSD';
var
  I, N, LBA: LongWord;
  S: TMSCSession;
  C: TScsiCdb;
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
  SDDetach;
  SessionReset(S);
  if BeginCdb(S, $25, 0, 0) then Exit;
  if not SDAttach(Card) then Exit;
  for I := 0 to High(C) do C[I] := 0;
  C[0] := $12;
  C[4] := 36;
  if SessionBegin(S, 1, 6, C) then Exit;
  if not SessionBegin(S, 0, 6, C) then Exit;
  if (SessionIn(S, ReadBack, N) <> HAL_OK) or (N <> 36) then Exit;
  if (ReadBack[16] <> 83) or (ReadBack[17] <> 68) or not SessionAck(S) then Exit;
  if not BeginCdb(S, $25, 0, 0) then Exit;
  if (SessionIn(S, ReadBack, N) <> HAL_OK) or (N <> 8) then Exit;
  for I := 0 to 7 do PByte(OutWords)[88+I] := ReadBack[I];
  if not SessionAck(S) then Exit;
  if BeginCdb(S, $2A, LBA, 1) then Exit;
  if not BeginCdb(S, 3, 0, 18) then Exit;
  if (SessionIn(S, ReadBack, N) <> HAL_OK) or (N <> 18) then Exit;
  if (ReadBack[2] <> 7) or (ReadBack[12] <> $27) or not SessionAck(S) then Exit;
  if not BeginCdb(S, $28, 0, $FFFF) then Exit;
  OutWords[24] := S.Plan.Bytes;
  if S.Plan.Bytes <> 65535*512 then Exit;
  SessionAbort(S);
  if BeginCdb(S, $28, LBA, 2) or BeginCdb(S, $28, Card.Sectors, 1) then Exit;
  if not Fetch(S, LBA, Original) then Exit;
  OutWords[1] := 4;
  if not Fetch(S, LBA, ReadBack) or not Same(Original, ReadBack) then Exit;
  OutWords[1] := 5;
  {$ifdef WRITE_TEST}
  {$I identity.inc}
  if not SDAttach(Card, True) then Exit;
  for I := 0 to 511 do Pattern[I] := Original[I] xor Byte((I*73+17) or 1);
  OutWords[1] := 6;
  if Store(S, LBA, Pattern) then
    if Fetch(S, LBA, ReadBack) and Same(Pattern, ReadBack) then OutWords[20] := 1;
  OutWords[1] := 7;
  SessionAbort(S);
  if not Store(S, LBA, Original) then Exit;
  OutWords[1] := 8;
  if not Fetch(S, LBA, ReadBack) or not Same(Original, ReadBack) then Exit;
  OutWords[21] := 1;
  if OutWords[20] = 0 then Exit;
  {$endif}
  SDDetach;
  if BeginCdb(S, $28, LBA, 1) then Exit;
  OutWords[1] := 0;
  OutWords[0] := $53443034;
end;

end.
