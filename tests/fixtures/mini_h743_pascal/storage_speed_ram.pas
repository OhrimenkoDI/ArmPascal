unit storage_speed_ram;
{$mode objfpc}{$H-}

interface

procedure ProbeSpeed(OutWords: PLongWord); cdecl;
procedure Tick; cdecl;

implementation

uses stm32h7xx_hal, weact_nor_ro, weact_sdmmc1;

const RCC = $58024400;
  DEMCR = $E000EDFC;
  DWT = $E0001000;
  Counter = DWT+4;
  BytesPerSample = 32768;
  Samples = 5;

type
  TBatch = array[0..(BytesPerSample div SizeOf(TSDSector))-1] of TSDSector;
  PBatch = ^TBatch;
  PSector = ^TSDSector;
  PBlock = ^TNorBlock;

var
  Card: TSDCard;
  Buffers: array[0..2*BytesPerSample+30] of Byte;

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
      Wr(RCC+$4C, Rd(RCC+$4C) and not $10030); { SDMMC1 PLL1Q, QSPI HCLK }
      Exit(True);
    end;
end;

procedure Tick; cdecl; public name 'Tick';
begin
  HAL_IncTick;
end;

procedure Sync; assembler; nostackframe;
asm
  dsb
  isb
end;

function ReadRange(Medium: Byte; Dest: PByte; Batch: Boolean): Boolean;
var I: LongWord;
begin
  Result := False;
  if Medium = 0 then
  begin
    if Batch then Exit(SDReadBlocks(Card,0,PBatch(Dest)^));
    for I := 0 to (BytesPerSample div SizeOf(TSDSector))-1 do
      if not SDRead(Card,I,PSector(@Dest[I*SizeOf(TSDSector)])^) then Exit;
  end
  else
    for I := 0 to (BytesPerSample div NOR_BlockBytes)-1 do
      if NorRead(Medium-1,I,PBlock(@Dest[I*NOR_BlockBytes])^) <> 0 then Exit;
  Result := True;
end;

procedure Measure(OutWords: PLongWord);
var
  Ref, Data: PByte;
  I, Pass, Start, Ms, Elapsed, Offset: LongWord;
  Medium: Byte;
begin
  Ref := PByte((PtrUInt(@Buffers[0])+31) and not PtrUInt(31));
  Data := @Ref[BytesPerSample];
  for Medium := 0 to 2 do
  begin
    OutWords[1] := 10+10*Medium;
    if not ReadRange(Medium, Ref, False) then Exit;
    for Pass := 0 to Samples-1 do
    begin
      { An unchanged destination must fail even with erased or blank media. }
      for I := 0 to BytesPerSample-1 do Data[I] := not Ref[I];
      OutWords[1] := 11+10*Medium;
      Offset := 12+2*(Samples*Medium+Pass);
      Ms := HAL_GetTick;
      Sync;
      Start := Rd(Counter);
      if not ReadRange(Medium, Data, True) then Exit;
      Sync;
      Elapsed := Rd(Counter)-Start;
      OutWords[Offset+1] := HAL_GetTick-Ms;
      OutWords[Offset] := Elapsed;
      OutWords[1] := 12+10*Medium;
      if Elapsed = 0 then Exit;
      OutWords[1] := 13+10*Medium;
      for I := 0 to BytesPerSample-1 do
        if Data[I] <> Ref[I] then Exit;
    end;
  end;
  OutWords[1] := 0;
  OutWords[0] := $53424432;
end;

procedure ProbeSpeed(OutWords: PLongWord); cdecl; public name 'ProbeSpeed';
var
  I, OldTrace, OldCtrl, OldCount, Start: LongWord;
begin
  for I := 0 to 47 do OutWords[I] := 0;
  OutWords[1] := 1;
  OutWords[2] := Rd($E000ED14);
  if (OutWords[2] and $30000) <> 0 then Exit;
  if not Clock48 then Exit;
  OutWords[1] := 2;
  if HAL_Init <> 0 then Exit;
  OutWords[3] := Rd($E000E014);
  OutWords[4] := Rd(RCC+$18);
  OutWords[5] := Rd(RCC+$10);
  if (OutWords[3] <> 63999) or ((OutWords[4] and $F0F) <> 0) or
     ((OutWords[5] and $38) <> 0) then Exit;
  OutWords[1] := 3;
  if not SDStart(Card,48000000,True) then Exit;
  OutWords[1] := 4;
  if NorOpen(0) <> 0 then Exit;
  OutWords[1] := 5;
  if NorOpen(1) <> 0 then Exit;
  OutWords[6] := Rd(RCC+$4C);
  OutWords[7] := Rd(RCC+$50);
  OutWords[8] := Rd($52007004);
  OutWords[9] := Rd($40013008);
  OutWords[10] := Rd($52005000);
  OutWords[11] := BytesPerSample;
  OutWords[1] := 6;
  OldTrace := Rd(DEMCR);
  Wr(DEMCR, OldTrace or $01000000);
  Wr(DWT+$FB0, $C5ACCE55);
  OldCtrl := Rd(DWT);
  OldCount := Rd(Counter);
  Wr(DWT, OldCtrl or 1);
  Sync;
  Start := Rd(Counter);
  Sync;
  if ((OldCtrl and $02000000) = 0) and (Rd(Counter) <> Start) then
    Measure(OutWords);
  Wr(DWT, OldCtrl and not 1);
  Wr(Counter, OldCount);
  Wr(DWT, OldCtrl);
  Wr(DEMCR, OldTrace);
  FillChar(Buffers, SizeOf(Buffers), 0);
  FillChar(Card, SizeOf(Card), 0);
  Sync;
end;

end.
