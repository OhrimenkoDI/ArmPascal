{ Transport-independent SCSI planning for WeAct SD and NOR block devices.
  Serialize commands. The caller supplies the current geometry of the chosen LUN.
  Never start data transfer until BOT has checked direction and host byte count. }
unit weact_msc_scsi;
{$mode objfpc}{$H-}

interface

const
  scFailed = 0;
  scComplete = 1;
  scInquiry = 2;
  scSense = 3;
  scCapacity = 4;
  scRead = 5;
  scWrite = 6;
  scBlockBytes = 4096;

type
  TScsiCdb = array[0..15] of Byte;
  TScsiSense = array[0..17] of Byte;
  TScsiState = record
    { Latest error for each LUN. High byte is the sense key, low byte is ASC. }
    Pending: array[0..1] of Word;
  end;
  TScsiPlan = record
    LBA, Blocks, Bytes: LongWord;
    Action: Byte;
  end;

procedure ScsiReset(var State: TScsiState);
procedure ScsiIoError(var State: TScsiState; Lun: Byte; Writing: Boolean);
procedure ScsiPrepare(var State: TScsiState; Lun, CdbLength: Byte;
  constref Cdb: TScsiCdb; Capacity: LongWord; ProtectedMedia: Boolean; out Plan: TScsiPlan;
  BlockBytes: LongWord = scBlockBytes);
procedure ScsiSenseData(constref State: TScsiState; Lun: Byte; out Data: TScsiSense);
procedure ScsiSenseDelivered(var State: TScsiState; Lun: Byte);

implementation

procedure ScsiReset(var State: TScsiState);
begin
  State.Pending[0] := 0;
  State.Pending[1] := 0;
end;

procedure ScsiIoError(var State: TScsiState; Lun: Byte; Writing: Boolean);
begin
  if Lun > 1 then Exit;
  if Writing then State.Pending[Lun] := $0303
  else State.Pending[Lun] := $0311;
end;

procedure ScsiSenseData(constref State: TScsiState; Lun: Byte; out Data: TScsiSense);
var
  I: LongWord;
  Error: Word;
begin
  if Lun > 1 then Error := $0525
  else Error := State.Pending[Lun];
  for I := 0 to High(Data) do Data[I] := 0;
  Data[0] := $70;
  Data[2] := Error shr 8;
  Data[7] := SizeOf(Data)-8;
  Data[12] := Byte(Error);
end;

procedure ScsiSenseDelivered(var State: TScsiState; Lun: Byte);
begin
  if Lun <= 1 then State.Pending[Lun] := 0;
end;

procedure ScsiPrepare(var State: TScsiState; Lun, CdbLength: Byte;
  constref Cdb: TScsiCdb; Capacity: LongWord; ProtectedMedia: Boolean; out Plan: TScsiPlan;
  BlockBytes: LongWord);
var
  Op, Size: Byte;
  LBA, N: LongWord;
begin
  Plan.Action := scFailed;
  Plan.LBA := 0;
  Plan.Blocks := 0;
  Plan.Bytes := 0;
  if Lun > 1 then Exit;
  if (BlockBytes <> 512) and (BlockBytes <> 4096) then
  begin
    State.Pending[Lun] := $0524;
    Exit;
  end;
  Op := Cdb[0];
  case Op of
    $00, $03, $12: Size := 6;
    $25, $28, $2A: Size := 10;
    else begin State.Pending[Lun] := $0520; Exit; end;
  end;
  if (CdbLength <> Size) or (Cdb[Size-1] <> 0) then
  begin
    State.Pending[Lun] := $0524;
    Exit;
  end;
  if (Op = $12) or (Op = $03) then
  begin
    { Standard inquiry only. Fixed-format sense only. }
    if (Cdb[1] <> 0) or (Cdb[2] <> 0) or ((Op = $03) and (Cdb[3] <> 0)) then
    begin
      State.Pending[Lun] := $0524;
      Exit;
    end;
    N := (LongWord(Cdb[3]) shl 8) or Cdb[4];
    if Op = $12 then
    begin
      Plan.Action := scInquiry;
      Plan.Bytes := 36;
    end
    else
    begin
      Plan.Action := scSense;
      Plan.Bytes := SizeOf(TScsiSense);
    end;
    if N < Plan.Bytes then Plan.Bytes := N;
    Exit;
  end;
  if (Op = $00) or (Op = $25) then
  begin
    for N := 1 to Size-2 do
      if Cdb[N] <> 0 then begin State.Pending[Lun] := $0524; Exit; end;
  end
  else if ((Cdb[1] and $E7) <> 0) or (Cdb[6] <> 0) then
  begin
    { DPO and FUA are compatible with uncached synchronous operation. }
    State.Pending[Lun] := $0524;
    Exit;
  end;
  if Capacity = 0 then begin State.Pending[Lun] := $023A; Exit; end;
  if Op = $00 then begin Plan.Action := scComplete; Exit; end;
  if Op = $25 then begin Plan.Action := scCapacity; Plan.Bytes := 8; Exit; end;
  N := (LongWord(Cdb[7]) shl 8) or Cdb[8];
  if N = 0 then begin Plan.Action := scComplete; Exit; end;
  LBA := (LongWord(Cdb[2]) shl 24) or (LongWord(Cdb[3]) shl 16) or
         (LongWord(Cdb[4]) shl 8) or Cdb[5];
  if (LBA >= Capacity) or (N > LongWord(Capacity-LBA)) then
  begin
    State.Pending[Lun] := $0521;
    Exit;
  end;
  if (Op = $2A) and ProtectedMedia then begin State.Pending[Lun] := $0727; Exit; end;
  Plan.LBA := LBA;
  Plan.Blocks := N;
  Plan.Bytes := N*BlockBytes;
  if Op = $28 then Plan.Action := scRead
  else Plan.Action := scWrite;
end;

end.
