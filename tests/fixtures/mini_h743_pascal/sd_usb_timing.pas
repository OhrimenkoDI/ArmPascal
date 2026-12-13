{ SRAM-only probe. No addresses, command tags, serials or payload in samples.
  Each of two snapshots holds a 16-word header and 128 three-word readings. }
unit sd_usb_timing;
{$mode objfpc}{$H-}

interface

procedure TimingEnable;
procedure TimingDisable;
procedure TimingReset;
procedure TimingSave(Dest: PLongWord);
procedure TimingRead(Sectors: LongWord);
procedure TimingDone;
procedure TimingCardStart;
procedure TimingCardDone(Cmd, Count: LongWord);

implementation

const
  DEMCR = $E000EDFC;
  DWT = $E0001000;
  Counter = DWT+4;

type
  TSample = record
    Sectors, Total, Medium: LongWord;
  end;
  TSnapshot = record
    Magic, Group, Rows, Errors, Clock, Bus, Cache, RCC: LongWord;
    Groups: array[1..8] of LongWord;
    Samples: array[0..127] of TSample;
  end;

var
  T: TSnapshot;
  PrevTrace, PrevCtrl, PrevTicks: LongWord;
  Started, CardStart, CardCycles, Expected, Received: LongWord;
  Reading: Boolean;

function Reg(Addr: LongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

procedure SetReg(Addr, Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
  dsb
  isb
end;

procedure TimingEnable;
begin
  PrevTrace := Reg(DEMCR);
  SetReg(DEMCR,PrevTrace or $01000000);
  SetReg(DWT+$FB0,$C5ACCE55);
  PrevCtrl := Reg(DWT);
  PrevTicks := Reg(Counter);
  SetReg(DWT,PrevCtrl or 1);
end;

procedure TimingDisable;
begin
  SetReg(DWT,PrevCtrl and not 1);
  SetReg(Counter,PrevTicks);
  SetReg(DWT,PrevCtrl);
  SetReg(DEMCR,PrevTrace);
end;

procedure TimingReset;
begin
  FillChar(T,SizeOf(T),0);
  Reading := False;
  T.Magic := $54494D31;
  {$ifdef SD_BOT_SINGLE}
  T.Group := 1;
  {$else}
  T.Group := 8;
  {$endif}
end;

procedure TimingSave(Dest: PLongWord);
begin
  if Reading or (SizeOf(T) <> 1600) then Inc(T.Errors);
  T.Clock := Reg($E000E014);
  T.Bus := Reg($52007004);
  T.Cache := Reg($E000ED14);
  T.RCC := Reg($58024410);
  if SizeOf(T) = 1600 then Move(T, Dest^, 1600);
end;

procedure TimingRead(Sectors: LongWord);
begin
  Started := Reg(Counter);
  if Reading then Inc(T.Errors);
  Reading := True;
  Expected := Sectors;
  Received := 0;
  CardCycles := 0;
end;

procedure TimingCardStart;
begin
  CardStart := Reg(Counter);
end;

procedure TimingCardDone(Cmd, Count: LongWord);
begin
  Inc(CardCycles,LongWord(Reg(Counter)-CardStart));
  if (not Reading) or (Count < 1) or (Count > T.Group) or
     ((Count = 1) and (Cmd <> 17)) or ((Count > 1) and (Cmd <> 18)) then
  begin
    Inc(T.Errors);
    Exit;
  end;
  Inc(T.Groups[Count]);
  Inc(Received,Count);
end;

procedure TimingDone;
var Elapsed: LongWord;
begin
  Elapsed := Reg(Counter)-Started;
  if (not Reading) or (Received <> Expected) or (T.Rows >= Length(T.Samples)) then
    Inc(T.Errors)
  else
  begin
    T.Samples[T.Rows].Sectors := Received;
    T.Samples[T.Rows].Total := Elapsed;
    T.Samples[T.Rows].Medium := CardCycles;
    Inc(T.Rows);
  end;
  Reading := False;
end;

end.
