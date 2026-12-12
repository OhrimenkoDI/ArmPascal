program MSCStorageProbe;
{$mode objfpc}{$H-}
uses weact_msc_storage;
var
  Block: TMSCBlock; public name 'StorageBuffer';
  Inquiry: TMSCInquiry; public name 'InquiryBuffer';
  Capacity: TMSCCapacity10; public name 'CapacityBuffer';

function Dispatch(Op, Lun: Byte; LBA, Count: LongWord): LongWord; public name 'StorageDispatch';
begin
  case Op of
    0: Result := MSC_Init(Lun);
    1: Result := MSC_Init(Lun, True);
    2: Result := MSC_BlockCount(Lun);
    3: Result := Ord(MSC_WriteProtected(Lun));
    4: Result := Ord(MSC_Inquiry(Lun, Inquiry));
    5: Result := Ord(MSC_ReadCapacity10(Lun, Capacity));
    6: Result := Ord(MSC_ValidRange(Lun, LBA, Count));
    7: Result := MSC_ReadBlock(Lun, LBA, Block);
    8: Result := MSC_WriteBlock(Lun, LBA, Block);
    else Result := $FFFFFFFF;
  end;
end;

begin
  { Keep the dispatch entry linked. No device I/O on reset. }
  if Dispatch(2, 0, 0, 0) <> 0 then Halt(1);
end.
