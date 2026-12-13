program SDGeometry;
{$mode objfpc}{$H-}

uses weact_msc_scsi, weact_sdmmc1, weact_sd_storage, weact_sd_session;

var
  Card: TSDCard;
  Data: TMSCBlock; public name 'GeometryData';

function Geometry(Op, Sectors, Blocks, BlockSize: LongWord): LongWord; public name 'Geometry';
var
  S: TMSCSession;
  Cmd: TScsiCdb;
  N: LongWord;
begin
  Result := $FFFFFFFF;
  SessionReset(S);
  Card.RCA := $12340000;
  Card.Sectors := Sectors;
  Cmd := Default(TScsiCdb);
  case Op of
    0:
      begin
        if not SDAttach(Card) then Exit;
        Cmd[0] := $25;
        if not SessionBegin(S, 0, 10, Cmd) then Exit;
        if SessionIn(S, Data, N) <> 0 then Exit;
        if SessionAck(S) then Result := N;
      end;
    1:
      begin
        Cmd[0] := $28;
        Cmd[7] := Byte(Blocks shr 8);
        Cmd[8] := Byte(Blocks);
        ScsiPrepare(S.State, 0, 10, Cmd, Sectors, False, S.Plan, BlockSize);
        if S.Plan.Action <> scFailed then Result := S.Plan.Bytes;
      end;
    2:
      begin
        if not SDAttach(Card) then Exit;
        Cmd[0] := $12;
        Cmd[4] := 36;
        if not SessionBegin(S, 0, 6, Cmd) then Exit;
        if SessionIn(S, Data, N) <> 0 then Exit;
        if SessionAck(S) then Result := N;
      end;
  end;
  SDDetach;
end;

begin
  if Geometry(1, 1, 1, 512) <> 512 then Halt(1);
end.
