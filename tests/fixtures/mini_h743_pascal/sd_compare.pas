unit sd_compare;
{$mode objfpc}{$H-}

interface
procedure ProbeSD(OutWords: PLongWord); cdecl;

implementation
uses weact_sdmmc1;

const
  RCC = $58024400;
  Counter = $E0001004;
  First = 4096;
  Blocks = 128;
type
  TSpan = array[0..Blocks-1] of TSDSector;
var
  Card: TSDCard absolute $24060010;
  MBR: TSDSector absolute $24060200;
  Backup: TSpan absolute $24020000;
  Payload: TSpan absolute $24030000;
  Dest: TSpan absolute $24040000;
  Times: array[0..4095] of LongWord absolute $24061000;

{$I clock.inc}
{$ifdef COMPARE}
{$I sector.inc}
{$ifdef SD_BATCH_TEST}
const GroupSize: array[0..15] of LongWord =
  (1,8,32,128, 128,32,8,1, 32,1,128,8, 8,128,1,32);

function RunTrial(Trial: LongWord): Boolean;
var I, J, Count, Start: LongWord;
begin
  Result := False;
  Count := GroupSize[Trial];
  for I := 0 to Blocks-1 do
    for J := 0 to 511 do Dest[I,J] := not Payload[I,J];
  I := 0;
  Start := Rd(Counter);
  while I < Blocks do
  begin
    if not SDWriteBlocks(Card, First+I, Payload[I..I+Count-1]) then Exit;
    Inc(I, Count);
  end;
  Times[2*Trial] := Rd(Counter)-Start;
  I := 0;
  Start := Rd(Counter);
  while I < Blocks do
  begin
    if not SDReadBlocks(Card, First+I, Dest[I..I+Count-1]) then Exit;
    Inc(I, Count);
  end;
  Times[2*Trial+1] := Rd(Counter)-Start;
  for I := 0 to Blocks-1 do
    for J := 0 to 511 do if Dest[I,J] <> Payload[I,J] then Exit;
  Result := True;
end;
{$else}

function RunTrial(Trial: LongWord): Boolean;
var
  I, J, Slot, Sector, Start, Budget: LongWord;
  Status: Byte;
  Old, Writing: Boolean;
begin
  Result := False;
  Old := (Trial mod 4 = 1) or (Trial mod 4 = 2);
  if Trial >= 8 then Old := not Old;
  for I := 0 to Blocks-1 do
    for J := 0 to 511 do Dest[I,J] := not Payload[I,J];
  for J := 0 to 1 do
  begin
    Writing := J = 0;
    for I := 0 to Blocks-1 do
    begin
      if Trial mod 8 < 4 then Slot := I else Slot := Order[I];
      if Slot >= Blocks then Exit;
      Sector := First + Slot;
      Budget := 2000000;
      Start := Rd(Counter);
      if Old then
      begin
        repeat
          if Writing then Status := SDCard_TryWriteSector(Sector, Payload[Slot])
          else Status := SDCard_TryReadSector(Sector, Dest[Slot]);
          Dec(Budget);
        until (Status <> SD_ERR_CARD_BUSY) or (Budget = 0);
        if Status <> SD_OK then Exit;
      end
      else if Writing then
      begin
        if not SDWrite(Card, Sector, Payload[Slot]) then Exit;
      end
      else if not SDRead(Card, Sector, Dest[Slot]) then Exit;
      Times[(Trial*2+J)*Blocks+I] := Rd(Counter)-Start;
    end;
  end;
  for I := 0 to Blocks-1 do
    for J := 0 to 511 do if Dest[I,J] <> Payload[I,J] then Exit;
  Result := True;
end;

{$endif}

function Restore: Boolean;
var I, J: LongWord;
begin
  Result := False;
  for I := 0 to Blocks-1 do
    if not SDWrite(Card, First+I, Backup[I]) then Exit;
  for I := 0 to Blocks-1 do
  begin
    if not SDRead(Card, First+I, Dest[I]) then Exit;
    for J := 0 to 511 do if Dest[I,J] <> Backup[I,J] then Exit;
  end;
  Result := True;
end;
{$endif}

procedure ProbeSD(OutWords: PLongWord); cdecl; public name 'ProbeSD';
var I, J, Trial, Seed, OldTrace, OldCtrl, OldCount: LongWord;
begin
  OutWords[0] := 0;
  OutWords[1] := 1;
  OutWords[2] := 0;
  OutWords[3] := 0;
  if (Rd($E000ED14) and $30000 <> 0) or not Clock48 then Exit;
  OutWords[1] := 2;
  if not SDStart(Card, 48000000, True) then Exit;
  OutWords[1] := 3;
  {$I identity.inc}
  if (Rd($52007004) <> $4002) or (Rd(RCC+$18) and $F0F <> 0)
     or (Rd(RCC+$10) and $38 <> 0) then Exit;
  OutWords[1] := 4;
  if not SDRead(Card, 0, MBR) then Exit;
  if (MBR[510] <> $55) or (MBR[511] <> $AA) or (MBR[450] <> 12)
     or (MBR[454] <> 0) or (MBR[455] <> 32) or (MBR[456] <> 0) or (MBR[457] <> 0) then Exit;
  for I := 462 to 509 do if MBR[I] <> 0 then Exit;
  OutWords[1] := 5;
  for I := 0 to Blocks-1 do
    if not SDRead(Card, First+I, Backup[I]) then Exit;
  {$ifdef COMPARE}
  OutWords[1] := 6;
  for I := 0 to Blocks-1 do
    for J := 0 to 511 do if Backup[I,J] <> Blank then Exit;
  {$ifndef SD_BATCH_TEST}
  SDCardRCA := Card.RCA shr 16;
  SDCardHighCapacity := True;
  sdIDMABuf := Pointer(SD_IDMA_BUF_ADDR);
  sdAsyncWriteActive := False;
  {$endif}
  OldTrace := Rd($E000EDFC);
  Wr($E000EDFC, OldTrace or $01000000);
  Wr($E0001FB0, $C5ACCE55);
  OldCtrl := Rd($E0001000);
  OldCount := Rd(Counter);
  Wr($E0001000, OldCtrl or 1);
  I := Rd(Counter);
  if Rd(Counter) = I then Exit;
  for Trial := 0 to 15 do
  begin
    OutWords[1] := 10+Trial;
    Seed := $21323F11 + (Trial mod 8) div 4;
    for I := 0 to Blocks-1 do
      for J := 0 to 511 do
      begin
        Seed := Seed xor (Seed shl 13);
        Seed := Seed xor (Seed shr 17);
        Seed := Seed xor (Seed shl 5);
        Payload[I,J] := Byte(Seed) xor Byte(Trial mod 4);
      end;
    if not RunTrial(Trial) then Break;
    OutWords[2] := Trial+1;
  end;
  Wr($E0001000, OldCtrl and not 1);
  Wr(Counter, OldCount);
  Wr($E0001000, OldCtrl);
  Wr($E000EDFC, OldTrace);
  if Card.Sectors = 0 then
  begin
    if not SDStart(Card, 48000000, True) then Exit;
    {$I identity.inc}
  end;
  if not Restore then Exit;
  OutWords[3] := 1;
  if OutWords[2] <> 16 then Exit;
  {$endif}
  OutWords[1] := 0;
  OutWords[0] := $53444331;
end;
end.
