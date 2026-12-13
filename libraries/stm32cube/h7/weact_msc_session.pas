{ One serialized command. BOT must validate host direction and length before
  calling SessionIn or SessionOut. Abort preserves per-LUN sense information. }
unit weact_msc_session;
{$mode objfpc}{$H-}

interface

uses stm32h7xx_hal_def, weact_msc_storage, weact_msc_scsi;

{$if MSC_BlockSize <> scBlockBytes}
  {$fatal Incompatible SCSI block size}
{$endif}

type
  TMSCSession = record
    State: TScsiState;
    Plan: TScsiPlan;
    Lun: Byte;
    AwaitingAck: Boolean;
  end;

procedure SessionReset(var S: TMSCSession);
procedure SessionAbort(var S: TMSCSession);
function SessionBegin(var S: TMSCSession; Lun, Len: Byte; constref Cdb: TScsiCdb): Boolean;
function SessionIn(var S: TMSCSession; var Data: TMSCBlock; out Count: LongWord): HAL_StatusTypeDef;
function SessionAck(var S: TMSCSession): Boolean;
function SessionOut(var S: TMSCSession; constref Data: TMSCBlock; Count: LongWord): HAL_StatusTypeDef;

implementation

procedure SessionAbort(var S: TMSCSession);
begin
  S.Plan.Action := scComplete;
  S.Plan.Blocks := 0;
  S.Plan.LBA := 0;
  S.Plan.Bytes := 0;
  S.AwaitingAck := False;
end;

procedure SessionReset(var S: TMSCSession);
begin
  ScsiReset(S.State);
  S.Lun := 0;
  SessionAbort(S);
end;

function SessionBegin(var S: TMSCSession; Lun, Len: Byte; constref Cdb: TScsiCdb): Boolean;
begin
  if S.AwaitingAck or (S.Plan.Bytes <> 0) then Exit(False);
  S.Lun := Lun;
  ScsiPrepare(S.State, Lun, Len, Cdb, MSC_BlockCount(Lun), MSC_WriteProtected(Lun), S.Plan);
  Result := S.Plan.Action <> scFailed;
  if Result and (S.Plan.Bytes = 0) then SessionAbort(S);
end;

procedure Failed(var S: TMSCSession; Writing: Boolean);
begin
  ScsiIoError(S.State, S.Lun, Writing);
  SessionAbort(S);
  S.Plan.Action := scFailed;
end;

procedure Advance(var S: TMSCSession);
begin
  if S.Plan.Blocks <= 1 then SessionAbort(S)
  else
  begin
    Inc(S.Plan.LBA);
    Dec(S.Plan.Blocks);
    Dec(S.Plan.Bytes, MSC_BlockSize);
    S.AwaitingAck := False;
  end;
end;

function SessionIn(var S: TMSCSession; var Data: TMSCBlock; out Count: LongWord): HAL_StatusTypeDef;
var
  Inquiry: TMSCInquiry;
  Capacity: TMSCCapacity10;
  Sense: TScsiSense;
begin
  Count := 0;
  if S.AwaitingAck then Exit(HAL_BUSY);
  Result := HAL_OK;
  case S.Plan.Action of
    scInquiry:
      if MSC_Inquiry(S.Lun, Inquiry) then Move(Inquiry[0], Data[0], S.Plan.Bytes)
      else Result := HAL_ERROR;
    scSense:
      begin
        ScsiSenseData(S.State, S.Lun, Sense);
        Move(Sense[0], Data[0], S.Plan.Bytes);
      end;
    scCapacity:
      if MSC_ReadCapacity10(S.Lun, Capacity) then Move(Capacity[0], Data[0], S.Plan.Bytes)
      else Result := HAL_ERROR;
    scRead: Result := MSC_ReadBlock(S.Lun, S.Plan.LBA, Data);
    else Exit(HAL_ERROR);
  end;
  if Result <> HAL_OK then
  begin
    Failed(S, False);
    Exit;
  end;
  Count := S.Plan.Bytes;
  if Count > MSC_BlockSize then Count := MSC_BlockSize;
  S.AwaitingAck := True;
end;

function SessionAck(var S: TMSCSession): Boolean;
begin
  if not S.AwaitingAck then Exit(False);
  if S.Plan.Action = scSense then ScsiSenseDelivered(S.State, S.Lun);
  Advance(S);
  Result := True;
end;

function SessionOut(var S: TMSCSession; constref Data: TMSCBlock; Count: LongWord): HAL_StatusTypeDef;
begin
  if (S.Plan.Action <> scWrite) or (Count <> MSC_BlockSize) then Exit(HAL_ERROR);
  Result := MSC_WriteBlock(S.Lun, S.Plan.LBA, Data);
  if Result = HAL_OK then Advance(S)
  else Failed(S, True);
end;

end.
