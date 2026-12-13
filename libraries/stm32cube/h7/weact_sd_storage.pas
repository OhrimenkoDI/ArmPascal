{ Single SDHC LUN for WeAct 04. The caller owns Card for the lifetime
  of the binding. Abort transfers before detaching or changing cards. }
unit weact_sd_storage;
{$mode objfpc}{$H-}

interface

uses weact_sdmmc1, stm32h7xx_hal_def;

const
  MSC_MaxLun = 0;
  MSC_BlockSize = SizeOf(TSDSector);

type
  TMSCBlock = TSDSector;
  { Define SD_BOT_SINGLE when RAM takes priority over read throughput. }
  {$ifndef SD_BOT_SINGLE}
  TMSCReadBatch = array[0..7] of TMSCBlock;
  {$endif}
  TMSCCapacity10 = array[0..7] of Byte;
  TMSCInquiry = array[0..35] of Byte;

procedure SDDetach;
function SDAttach(var Card: TSDCard; Writable: Boolean = False): Boolean;
function MSC_BlockCount(Lun: Byte): LongWord;
function MSC_WriteProtected(Lun: Byte): Boolean;
function MSC_Inquiry(Lun: Byte; var Reply: TMSCInquiry): Boolean;
function MSC_ReadCapacity10(Lun: Byte; var Reply: TMSCCapacity10): Boolean;
function MSC_ReadBlock(Lun: Byte; LBA: LongWord; var Data: TMSCBlock): HAL_StatusTypeDef;
function MSC_ReadBlocks(Lun: Byte; LBA: LongWord; var Data: array of TMSCBlock): HAL_StatusTypeDef;
function MSC_WriteBlock(Lun: Byte; LBA: LongWord; constref Data: TMSCBlock): HAL_StatusTypeDef;

implementation

var
  Current: ^TSDCard;
  AllowWrites: Boolean;

procedure SDDetach;
begin
  Current := nil;
  AllowWrites := False;
end;

function SDAttach(var Card: TSDCard; Writable: Boolean): Boolean;
begin
  SDDetach;
  Result := (Card.Sectors <> 0) and (Card.RCA <> 0);
  if not Result then Exit;
  Current := @Card;
  AllowWrites := Writable;
end;

function MSC_BlockCount(Lun: Byte): LongWord;
begin
  if (Lun <> 0) or (Current = nil) then Exit(0);
  Result := Current^.Sectors;
end;

function MSC_WriteProtected(Lun: Byte): Boolean;
begin
  if (MSC_BlockCount(Lun) = 0) or not AllowWrites then Exit(True);
  Result := (Current^.CSD[3] and $3000) <> 0;
end;

function MSC_Inquiry(Lun: Byte; var Reply: TMSCInquiry): Boolean;
const
  Name: string[28] = 'WeAct   SDHC MSC        0.01';
var I: LongWord;
begin
  if Lun <> 0 then Exit(False);
  Reply[0] := 0;
  Reply[1] := $80;
  Reply[2] := 2;
  Reply[3] := 2;
  Reply[4] := 31;
  for I := 5 to 7 do Reply[I] := 0;
  for I := 0 to 27 do Reply[I+8] := Byte(Name[I+1]);
  Result := True;
end;

function MSC_ReadCapacity10(Lun: Byte; var Reply: TMSCCapacity10): Boolean;
var Count, I: LongWord;
begin
  Count := MSC_BlockCount(Lun);
  if Count = 0 then Exit(False);
  for I := 0 to 3 do
  begin
    Reply[3-I] := Byte((Count-1) shr (8*I));
    Reply[7-I] := Byte(LongWord(MSC_BlockSize) shr (8*I));
  end;
  Result := True;
end;

function MSC_ReadBlock(Lun: Byte; LBA: LongWord; var Data: TMSCBlock): HAL_StatusTypeDef;
begin
  if LBA >= MSC_BlockCount(Lun) then Exit(HAL_ERROR);
  if SDRead(Current^, LBA, Data) then Exit(HAL_OK);
  Result := HAL_ERROR;
end;

function MSC_WriteBlock(Lun: Byte; LBA: LongWord; constref Data: TMSCBlock): HAL_StatusTypeDef;
begin
  if (LBA >= MSC_BlockCount(Lun)) or MSC_WriteProtected(Lun) then Exit(HAL_ERROR);
  if SDWrite(Current^, LBA, Data) then Exit(HAL_OK);
  Result := HAL_ERROR;
end;

function MSC_ReadBlocks(Lun: Byte; LBA: LongWord; var Data: array of TMSCBlock): HAL_StatusTypeDef;
begin
  if LBA >= MSC_BlockCount(Lun) then Exit(HAL_ERROR);
  if SDReadBlocks(Current^, LBA, Data) then Exit(HAL_OK);
  Result := HAL_ERROR;
end;

end.
