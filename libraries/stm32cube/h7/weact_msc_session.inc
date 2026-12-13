{$if (MSC_BlockSize <> 512) and (MSC_BlockSize <> 4096)}
  {$fatal Incompatible SCSI block size}
{$endif}

type
  TMSCSession = record
    State: TScsiState;
    Plan: TScsiPlan;
    Lun: Byte;
    AwaitingAck: Boolean;
    Serial: string[12];
    {$if declared(TMSCReadBatch)}
    PendingBlocks: Byte;
    {$endif}
  end;

procedure SessionReset(var S: TMSCSession);
procedure SessionAbort(var S: TMSCSession);
function SessionBegin(var S: TMSCSession; Lun, Len: Byte; constref Cdb: TScsiCdb): Boolean;
function SessionIn(var S: TMSCSession; var Data: TMSCBlock; out Count: LongWord): HAL_StatusTypeDef;
{$if declared(TMSCReadBatch)}
function SessionInBatch(var S: TMSCSession; var Data: TMSCReadBatch; out Count: LongWord): HAL_StatusTypeDef;
{$endif}
function SessionAck(var S: TMSCSession): Boolean;
function SessionOut(var S: TMSCSession; constref Data: TMSCBlock; Count: LongWord): HAL_StatusTypeDef;

implementation

procedure SessionAbort(var S: TMSCSession);
begin
  {$if declared(TMSCReadBatch)}
  S.PendingBlocks := 0;
  {$endif}
  S.Plan.Action := scComplete;
  S.Plan.Blocks := 0;
  S.Plan.LBA := 0;
  S.Plan.Bytes := 0;
  S.AwaitingAck := False;
end;

procedure SessionReset(var S: TMSCSession);
begin
  ScsiReset(S.State);
  S.Serial := '';
  S.Lun := 0;
  SessionAbort(S);
end;

function SessionBegin(var S: TMSCSession; Lun, Len: Byte; constref Cdb: TScsiCdb): Boolean;
begin
  if S.AwaitingAck or (S.Plan.Bytes <> 0) then Exit(False);
  if Lun > MSC_MaxLun then
  begin
    S.Plan.Action := scFailed;
    Exit(False);
  end;
  S.Lun := Lun;
  ScsiPrepare(S.State, Lun, Len, Cdb, MSC_BlockCount(Lun), MSC_WriteProtected(Lun), S.Plan, MSC_BlockSize, Length(S.Serial) = 12);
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
{$if declared(TMSCReadBatch)}
var Steps: LongWord;
{$else}
const Steps = 1;
{$endif}
begin
  {$if declared(TMSCReadBatch)}
  Steps := S.PendingBlocks;
  if Steps = 0 then Steps := 1;
  S.PendingBlocks := 0;
  {$endif}
  if S.Plan.Blocks <= Steps then SessionAbort(S)
  else
  begin
    Inc(S.Plan.LBA, Steps);
    Dec(S.Plan.Blocks, Steps);
    Dec(S.Plan.Bytes, Steps*MSC_BlockSize);
    S.AwaitingAck := False;
  end;
end;

function SessionIn(var S: TMSCSession; var Data: TMSCBlock; out Count: LongWord): HAL_StatusTypeDef;
var
  Inquiry: TMSCInquiry;
  Capacity: TMSCCapacity10;
  Sense: TScsiSense;
  Header: array[0..39] of Byte;
  Blocks, I: LongWord;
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
    scVpd, scFormatCapacity, scMode6, scMode10:
      begin
        for I := 0 to High(Header) do Header[I] := 0;
        if S.Plan.Action = scVpd then
        begin
          Header[1] := S.Plan.Page;
          if S.Plan.Page = 0 then
          begin
            Header[3] := 2;
            Header[5] := $80;
          end
          else
          begin
            Header[3] := 12;
            Move(S.Serial[1], Header[4], 12);
          end;
        end
        else if S.Plan.Action = scFormatCapacity then
        begin
          Blocks := MSC_BlockCount(S.Lun);
          if Blocks = 0 then Result := HAL_ERROR;
          Header[3] := 8;
          for I := 0 to 3 do Header[7-I] := Byte(Blocks shr (8*I));
          Header[8] := 2;
          Header[10] := MSC_BlockSize shr 8;
          Header[11] := MSC_BlockSize and 255;
        end
        else
        begin
          if S.Plan.Action = scMode6 then I := 4 else I := 8;
          if S.Plan.Page in [8,$3F] then
          begin
            Header[I] := 8;
            Header[I+1] := 18;
            Header[I+2] := 1; { RCD=1, WCE=0 }
            Inc(I,20);
          end;
          if S.Plan.Page in [$1C,$3F] then
          begin
            Header[I] := $1C;
            Header[I+1] := 10;
            Header[I+2] := 8; { DEXCPT, no informational exceptions }
            Inc(I,12);
          end;
          if S.Plan.Action = scMode6 then
          begin
            Header[0] := I-1;
            if MSC_WriteProtected(S.Lun) then Header[2] := $80;
          end
          else
          begin
            Header[1] := I-2;
            if MSC_WriteProtected(S.Lun) then Header[3] := $80;
          end;
        end;
        if Result = HAL_OK then Move(Header[0], Data[0], S.Plan.Bytes);
      end;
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

{$if declared(TMSCReadBatch)}
{ Only BOT opts into larger reads. The plan stays unchanged until the host
  acknowledges the final packet. Abort discards the entire pending batch. }
function SessionInBatch(var S: TMSCSession; var Data: TMSCReadBatch; out Count: LongWord): HAL_StatusTypeDef;
var N: LongWord;
begin
  Count := 0;
  if S.AwaitingAck then Exit(HAL_BUSY);
  if (S.Plan.Action <> scRead) or (S.Plan.Blocks <= 1) then
    Exit(SessionIn(S, Data[0], Count));
  N := S.Plan.Blocks;
  if N > Length(Data) then N := Length(Data);
  Result := MSC_ReadBlocks(S.Lun, S.Plan.LBA, Data[0..N-1]);
  if Result <> HAL_OK then
  begin
    Failed(S, False);
    Exit;
  end;
  Count := N*MSC_BlockSize;
  S.PendingBlocks := N;
  S.AwaitingAck := True;
end;
{$endif}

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
