{ WeAct MiniSTM32H743/H750, SDMMC1, 3.3V, synchronous single-sector IDMA.
  Caller supplies the kernel clock in Hz, a running core and AXI SRAM.
  No cache maintenance: reject cache-enabled access. SD v2 high capacity only. }
unit weact_sdmmc1;
{$mode objfpc}{$H-}

interface

type
  TSDCard = record
    RCA, Sectors, OCR, LastCommand, Status, Response: LongWord;
    CID, CSD: array[0..3] of LongWord;
  end;
  TSDSector = array[0..511] of Byte;

function SDStart(var Card: TSDCard; KernelHz: LongWord; Wide: Boolean): Boolean;
function SDRead(var Card: TSDCard; Sector: LongWord; var Data: TSDSector): Boolean;
function SDWrite(var Card: TSDCard; Sector: LongWord; constref Data: TSDSector): Boolean;

implementation

const
  RCC = $58024400;
  SD = $52007000;
  PortC = $58020800;
  PortD = $58020C00;
  ShortResponse = $100;
  LongResponse = $300;
  DataCommand = $40;
  R1Errors = $FDFFE008;
  DataErrors = $0800083A;

function Rd(A: LongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

procedure Wr(A, V: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

procedure Barrier; assembler; nostackframe;
asm
  dsb
end;

procedure Modify(A, Mask, Bits: LongWord);
begin
  Wr(A, (Rd(A) and not Mask) or Bits);
end;

procedure Delay(N: LongWord); assembler; nostackframe;
asm
.Lwait:
  subs r0, #1
  bne .Lwait
end;

function Send(var Card: TSDCard; Index, Arg, Flags: LongWord): Boolean;
var
  Budget, FinalFlag: LongWord;
begin
  Result := False;
  Card.LastCommand := Index;
  if Flags = 0 then FinalFlag := $80 else FinalFlag := $40;
  Wr(SD+$38, $1FE00FFF);
  Wr(SD+8, Arg);
  Wr(SD+12, $1000 or Index or Flags);
  Budget := 200000;
  repeat
    Card.Status := Rd(SD+$34);
    Dec(Budget);
  until ((Card.Status and (FinalFlag or 5)) <> 0) or (Budget = 0);
  Card.Response := Rd(SD+$14);
  if (Budget = 0) or ((Card.Status and 4) <> 0) then Exit;
  { ACMD41 returns R3 without a CRC. }
  if Index = 41 then Exit(True);
  if ((Card.Status and 1) <> 0) or ((Card.Status and FinalFlag) = 0) then Exit;
  if (Flags = 0) or (Flags = LongResponse) then Exit(True);
  if (Rd(SD+$10) and $3F) <> Index then Exit;
  case Index of
    3: Result := (Card.Response and $E000) = 0;
    8: Result := (Card.Response and $FFF) = $1AA;
    else Result := (Card.Response and R1Errors) = 0;
  end;
end;

function Ready(var Card: TSDCard): Boolean;
var
  I: LongWord;
begin
  for I := 1 to 10000 do
  begin
    if not Send(Card, 13, Card.RCA, ShortResponse) then Exit(False);
    if (Card.Response and $1F00) = $900 then Exit(True);
  end;
  Result := False;
end;

function SDStart(var Card: TSDCard; KernelHz: LongWord; Wide: Boolean): Boolean;
var
  I, Size, Divider: LongWord;
begin
  Result := False;
  Card.Sectors := 0;
  Card.LastCommand := $FFFFFFFF;
  if (KernelHz < 1000000) or (KernelHz > 200000000) then Exit;
  Modify(RCC+$E0, 0, $C);
  Modify(RCC+$D4, 0, $10000);
  if (Rd(RCC+$D4) and $10000) = 0 then Exit;
  Modify(RCC+$7C, 0, $10000);
  Modify(RCC+$7C, $10000, 0);
  Modify(PortC+$24, $FFFFF, $CCCCC);
  Modify(PortD+$20, $F00, $C00);
  Modify(PortC+4, $1F00, 0);
  Modify(PortD+4, 4, 0);
  Modify(PortC+8, 0, $03FF0000);
  Modify(PortD+8, 0, $30);
  Modify(PortC+12, $03FF0000, $00550000);
  Modify(PortD+12, $30, $10);
  Modify(PortC, $03FF0000, $02AA0000);
  Modify(PortD, $30, $20);
  Divider := (KernelHz+799999) div 800000;
  Wr(SD+4, Divider);
  Wr(SD, 3);
  Delay(300000);
  if not Send(Card, 0, 0, 0) then Exit;
  if not Send(Card, 8, $1AA, ShortResponse) then Exit;
  for I := 1 to 1200 do
  begin
    if not Send(Card, 55, 0, ShortResponse) then Exit;
    if not Send(Card, 41, $40FF8000, ShortResponse) then Exit;
    Card.OCR := Card.Response;
    if (Card.OCR and $80000000) <> 0 then Break;
    Delay(60000);
  end;
  if (Card.OCR and $C0000000) <> $C0000000 then Exit;
  if not Send(Card, 2, 0, LongResponse) then Exit;
  for I := 0 to 3 do Card.CID[I] := Rd(SD+$14+4*I);
  if not Send(Card, 3, 0, ShortResponse) then Exit;
  Card.RCA := Card.Response and $FFFF0000;
  if Card.RCA = 0 then Exit;
  if not Send(Card, 9, Card.RCA, LongResponse) then Exit;
  for I := 0 to 3 do Card.CSD[I] := Rd(SD+$14+4*I);
  if (Card.CSD[0] shr 30) <> 1 then Exit;
  Size := ((Card.CSD[1] and $3F) shl 16) or (Card.CSD[2] shr 16);
  if Size = $3FFFFF then Exit;
  if not Send(Card, 7, Card.RCA, ShortResponse) then Exit;
  if not Ready(Card) then Exit;
  Divider := (KernelHz+23999999) div 24000000;
  if Wide then
  begin
    if not Send(Card, 55, Card.RCA, ShortResponse) then Exit;
    if not Send(Card, 6, 2, ShortResponse) then Exit;
    Divider := Divider or $4000;
  end;
  Wr(SD+4, Divider);
  if not Ready(Card) then Exit;
  Card.Sectors := (Size+1) shl 10;
  Result := True;
end;

function Transfer(var Card: TSDCard; Sector, Address: LongWord; Writing: Boolean): Boolean;
var
  Cmd, Control, Budget: LongWord;
begin
  Result := False;
  if (Sector >= Card.Sectors) or ((Address and 31) <> 0) or
     (Address < $24000000) or (Address > $2407FE00) then Exit;
  if (Rd($E000ED14) and $10000) <> 0 then Exit;
  if Writing and ((Card.CSD[3] and $3000) <> 0) then Exit;
  if not Ready(Card) then Exit;
  if Writing then begin Cmd := 24; Control := $90; end
  else begin Cmd := 17; Control := $92; end;
  Wr(SD+$2C, 0);
  Wr(SD+$24, $00FFFFFF);
  Wr(SD+$28, 512);
  Wr(SD+$2C, Control);
  Wr(SD+$58, Address);
  Barrier;
  Wr(SD+$50, 1);
  if Send(Card, Cmd, Sector, ShortResponse or DataCommand) then
  begin
    Budget := 3000000;
    repeat
      Card.Status := Rd(SD+$34);
      Dec(Budget);
    until ((Card.Status and (DataErrors or $100)) <> 0) or (Budget = 0);
    Result := (Card.Status and (DataErrors or $100)) = $100;
  end;
  Wr(SD+$50, 0);
  Wr(SD+$2C, 0);
  Barrier;
  if Result then Result := Ready(Card);
end;

function SDRead(var Card: TSDCard; Sector: LongWord; var Data: TSDSector): Boolean;
begin
  Result := Transfer(Card, Sector, PtrUInt(@Data[0]), False);
end;

function SDWrite(var Card: TSDCard; Sector: LongWord; constref Data: TSDSector): Boolean;
begin
  Result := Transfer(Card, Sector, PtrUInt(@Data[0]), True);
end;

end.
