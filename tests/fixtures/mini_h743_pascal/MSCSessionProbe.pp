program MSCSessionProbe;
{$mode objfpc}{$H-}
uses weact_msc_session, weact_msc_storage, weact_msc_scsi;
var
  Block: TMSCBlock; public name 'StorageBuffer';
  Inquiry: TMSCInquiry; public name 'InquiryBuffer';
  Capacity: TMSCCapacity10; public name 'CapacityBuffer';
  S: TMSCSession;
  Cdb: TScsiCdb; public name 'CommandBuffer';

function Dispatch(Op, Lun: Byte; LBA, Count: LongWord): LongWord; public name 'StorageDispatch';
var
  N: LongWord;
begin
  case Op of
    0: Result := MSC_Init(Lun);
    1: Result := MSC_Init(Lun, True);
    2: Result := MSC_BlockCount(Lun);
    3: Result := Ord(MSC_WriteProtected(Lun));
    4: Result := Ord(MSC_Inquiry(Lun, Inquiry));
    5: Result := Ord(MSC_ReadCapacity10(Lun, Capacity));
    6: Result := Ord(MSC_ValidRange(Lun, LBA, Count));
    7, 8:
      begin
        Cdb := Default(TScsiCdb);
        if Op = 7 then Cdb[0] := $28 else Cdb[0] := $2A;
        Cdb[2] := Byte(LBA shr 24);
        Cdb[3] := Byte(LBA shr 16);
        Cdb[4] := Byte(LBA shr 8);
        Cdb[5] := Byte(LBA);
        Cdb[8] := 1;
        if not SessionBegin(S, Lun, 10, Cdb) then Exit(1);
        if Op = 8 then Exit(SessionOut(S, Block, SizeOf(Block)));
        Result := SessionIn(S, Block, N);
        if Result = 0 then
          if (N <> SizeOf(Block)) or not SessionAck(S) then Exit(1);
      end;
    9: begin SessionReset(S); Result := 0; end;
    10: Result := Ord(SessionBegin(S, Lun, Byte(Count), Cdb));
    11: begin Result := SessionIn(S, Block, N); Result := (Result shl 16) or N; end;
    12: Result := Ord(SessionAck(S));
    13: Result := SessionOut(S, Block, Count);
    14: begin SessionAbort(S); Result := 0; end;
    15: Result := S.Plan.Bytes;
    16: Result := S.Plan.Action;
    17: Result := S.Plan.LBA;
    else Result := $FFFFFFFF;
  end;
end;

begin
  if Dispatch(9, 0, 0, 0) <> 0 then Halt(1);
end.
