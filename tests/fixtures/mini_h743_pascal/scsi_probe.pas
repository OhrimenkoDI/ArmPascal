unit scsi_probe;
{$mode objfpc}{$H-}

interface
uses weact_msc_scsi;

type
  TInput = record
    Capacity: LongWord;
    Lun, Len, ProtectedMedia, Event: Byte;
    Cdb: TScsiCdb;
  end;
  TOutput = record
    LBA, Blocks, Bytes: LongWord;
    Action: Byte;
    Sense: TScsiSense;
    Marker: Byte;
  end;
  PInput = ^TInput;
  POutput = ^TOutput;

procedure RunScsi(Request: PInput; Reply: POutput; Count: LongWord); cdecl;

implementation

{$if (SizeOf(TInput) <> 24) or (SizeOf(TOutput) <> 32)}
  {$fatal Incorrect probe layout}
{$endif}

procedure RunScsi(Request: PInput; Reply: POutput; Count: LongWord); cdecl; public name 'RunScsi';
var
  State: TScsiState;
  Plan: TScsiPlan;
begin
  ScsiReset(State);
  while Count > 0 do
  begin
    case Request^.Event of
      1: ScsiReset(State);
      2, 3: ScsiIoError(State, Request^.Lun, Request^.Event = 3);
    end;
    ScsiPrepare(State, Request^.Lun, Request^.Len, Request^.Cdb, Request^.Capacity,
      Request^.ProtectedMedia <> 0, Plan);
    Reply^.Action := Plan.Action;
    Reply^.LBA := Plan.LBA;
    Reply^.Blocks := Plan.Blocks;
    Reply^.Bytes := Plan.Bytes;
    ScsiSenseData(State, Request^.Lun, Reply^.Sense);
    Reply^.Marker := $A5;
    if (Request^.Event = 4) and (Plan.Action = scSense) and (Plan.Bytes > 0) then
      ScsiSenseDelivered(State, Request^.Lun);
    Inc(Request);
    Inc(Reply);
    Dec(Count);
  end;
end;

end.
