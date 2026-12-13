unit session_ram;
{$mode objfpc}{$H-}

interface
uses weact_msc_session, weact_msc_scsi, weact_msc_storage, stm32h7xx_hal_def, w25qxx_spi1;

procedure RunSession(Output: PLongWord); cdecl;

implementation

var
  S: TMSCSession;
  B: TMSCBlock;
  C: TScsiCdb;
  N, Checks, FirstFailure: LongWord;

procedure Check(OK: Boolean);
begin
  Inc(Checks);
  if (not OK) and (FirstFailure = 0) then FirstFailure := Checks;
end;

function Start(Op, Lun: Byte; Count: Byte): Boolean;
var
  I: LongWord;
begin
  for I := 0 to High(C) do C[I] := 0;
  C[0] := Op;
  if Op in [$03, $12] then
  begin
    C[4] := Count;
    Result := SessionBegin(S, Lun, 6, C);
  end
  else
  begin
    C[8] := Count;
    Result := SessionBegin(S, Lun, 10, C);
  end;
end;

procedure Sense(Lun, Key, Code: Byte; Ack: Boolean);
begin
  Check(Start(3, Lun, 18));
  Check((SessionIn(S, B, N) = HAL_OK) and (N = 18));
  Check((B[0] = $70) and (B[2] = Key) and (B[7] = 10) and (B[12] = Code));
  if Ack then Check(SessionAck(S)) else SessionAbort(S);
end;

procedure RunSession(Output: PLongWord); cdecl; public name 'RunSession';
var
  I, J, Errors: LongWord;
begin
  Checks := 0;
  FirstFailure := 0;
  Errors := 0;
  SessionReset(S);
  Check(MSC_Init(0, True) = HAL_OK);
  Check(MSC_Init(1) = HAL_OK);
  Check(Start($12, 1, 16));
  B[16] := $A5;
  Check((SessionIn(S, B, N) = HAL_OK) and (N = 16) and (B[16] = $A5) and (B[8] = 87));
  Check(not Start($25, 0, 0));
  Check((SessionIn(S, B, N) = HAL_BUSY) and (N = 0));
  Check(SessionAck(S));
  Check(not SessionAck(S));
  Check(Start($25, 1, 0));
  Check((SessionIn(S, B, N) = HAL_OK) and (N = 8) and (B[2] = 15) and (B[3] = 255) and (B[6] = 16));
  Check(SessionAck(S));
  Check(not Start($2A, 1, 1));
  Sense(1, 7, $27, False);
  Sense(0, 0, 0, True);
  Sense(1, 7, $27, True);
  Sense(1, 0, 0, True);
  Check(Start($2A, 0, 2));
  Check(SessionOut(S, B, 4095) = HAL_ERROR);
  Check((S.Plan.Bytes = 8192) and (EraseCount = 0));
  Check(SessionIn(S, B, N) = HAL_ERROR);
  for J := 0 to 1 do
  begin
    for I := 0 to High(B) do B[I] := Byte(I*37 + J*73 + 19);
    Check((S.Plan.LBA = J) and (S.Plan.Bytes = (2-J)*4096));
    Check(SessionOut(S, B, 4096) = HAL_OK);
  end;
  Check((S.Plan.Action = scComplete) and (EraseCount = 2));
  Check(SessionOut(S, B, 4096) = HAL_ERROR);
  Check(Start($28, 0, 2));
  for J := 0 to 1 do
  begin
    Check((SessionIn(S, B, N) = HAL_OK) and (N = 4096));
    Check((S.Plan.LBA = J) and (S.Plan.Bytes = (2-J)*4096));
    for I := 0 to High(B) do
      if B[I] <> Byte(I*37 + J*73 + 19) then Inc(Errors);
    Check(SessionAck(S));
  end;
  Check((S.Plan.Action = scComplete) and (Errors = 0));
  Check(Start($28, 0, 2));
  Check(SessionIn(S, B, N) = HAL_OK);
  Check(SessionAck(S));
  FailRead := True;
  Check((SessionIn(S, B, N) = HAL_TIMEOUT) and (N = 0));
  Check((S.Plan.Action = scFailed) and (S.Plan.Bytes = 0) and not SessionAck(S));
  FailRead := False;
  Sense(0, 3, $11, True);
  Check(Start($2A, 0, 1));
  FailErase := True;
  Check(SessionOut(S, B, 4096) = HAL_TIMEOUT);
  Check(S.Plan.Action = scFailed);
  Sense(0, 3, 3, True);
  Check(Start($28, 1, 0));
  Check(S.Plan.Action = scComplete);
  Output[1] := Checks;
  Output[2] := FirstFailure;
  Output[3] := Errors;
  Output[4] := EraseCount;
  Output[5] := ProgramCount;
  Output[6] := Unexpected;
  Output[0] := $53435349;
end;

end.
