unit sd_bot_speed_ram;
{$mode objfpc}{$H-}

interface

procedure ProbeUSB(OutWords: PLongWord); cdecl;
procedure Tick; cdecl;

implementation

uses stm32h7xx_hal, weact_sd_bot, weact_sd_storage, weact_sdmmc1;

const RCC = $58024400;
  DEMCR = $E000EDFC;
  DWT = $E0001000;
  Counter = DWT+4;
  BytesPerSample = 32768;
  Samples = 5;

type
  PSector = ^TSDSector;

var
  Card: TSDCard;
  B: TBot;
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
      Wr(RCC+$4C, Rd(RCC+$4C) and not $10000); { SDMMC1 PLL1Q }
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

{ One READ(10), 64 sectors at LBA 0. Exercise the actual BOT packet path,
  with immediate acknowledgements in RAM instead of a USB controller. }
function Request(Data: PByte): Boolean;
var
  CBW: array[0..30] of Byte;
  Packet: PByte;
  I: LongWord;
begin
  Result := False;
  FillChar(CBW,SizeOf(CBW),0);
  CBW[0] := $55; CBW[1] := $53; CBW[2] := $42; CBW[3] := $43;
  CBW[4] := $71;
  CBW[9] := $80; CBW[12] := $80; CBW[14] := 10;
  CBW[15] := $28; CBW[23] := 64;
  if not BotReceive(B,@CBW[0],31) then Exit;
  for I := 0 to (BytesPerSample div 64)-1 do
  begin
    if BotNextIn(B,Packet) <> 64 then Exit;
    Move(Packet^, Data[I*64], 64);
    if not BotAck(B) then Exit;
  end;
  if BotNextIn(B,Packet) <> 13 then Exit;
  if (Packet[4] <> $71) or (Packet[12] <> 0) or (B.Residue <> 0) then Exit;
  Result := BotAck(B) and BotCanReceive(B);
end;

procedure Measure(OutWords: PLongWord);
var
  Ref, Data: PByte;
  I, Pass, Start, Ms: LongWord;
begin
  Ref := PByte((PtrUInt(@Buffers[0])+31) and not PtrUInt(31));
  Data := @Ref[BytesPerSample];
  BotReset(B);
  OutWords[1] := 10;
  for I := 0 to 63 do
    if not SDRead(Card,I,PSector(@Ref[I*512])^) then Exit;
  for Pass := 0 to Samples-1 do
  begin
    for I := 0 to BytesPerSample-1 do Data[I] := not Ref[I];
    OutWords[1] := 11;
    Ms := HAL_GetTick;
    Sync;
    Start := Rd(Counter);
    if not Request(Data) then Exit;
    Sync;
    OutWords[12+2*Pass] := Rd(Counter)-Start;
    OutWords[13+2*Pass] := HAL_GetTick-Ms;
    OutWords[1] := 12;
    for I := 0 to BytesPerSample-1 do
      if Data[I] <> Ref[I] then Exit;
  end;
  OutWords[1] := 0;
  OutWords[0] := $424F5431;
end;

procedure ProbeUSB(OutWords: PLongWord); cdecl; public name 'ProbeUSB';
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
  if not SDAttach(Card,False) then Exit;
  OutWords[6] := Rd(RCC+$4C);
  OutWords[7] := botBufferSize;
  OutWords[8] := Rd($52007004);
  OutWords[9] := SizeOf(B);
  OutWords[10] := Samples;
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
  SDDetach;
  FillChar(B,SizeOf(B),0);
  FillChar(Buffers, SizeOf(Buffers), 0);
  FillChar(Card, SizeOf(Card), 0);
  Sync;
end;

end.
