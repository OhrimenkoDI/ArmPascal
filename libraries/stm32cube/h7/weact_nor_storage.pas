unit weact_nor_storage;
{$mode objfpc}{$H-}

interface

uses stm32h7xx_hal_def, weact_nor_ro;

const
  MSC_SPI = 0;
  MSC_QSPI = 1;
  MSC_MaxLun = MSC_QSPI;
  MSC_BlockSize = NOR_BlockBytes;

type
  TMSCBlock = TNorBlock;
  TMSCCapacity10 = array[0..7] of Byte;
  TMSCInquiry = array[0..35] of Byte;

function MSC_BlockCount(Lun: Byte): LongWord;
function MSC_WriteProtected(Lun: Byte): Boolean;
function MSC_Inquiry(Lun: Byte; var Reply: TMSCInquiry): Boolean;
function MSC_ReadCapacity10(Lun: Byte; var Reply: TMSCCapacity10): Boolean;
function MSC_ReadBlock(Lun: Byte; LBA: LongWord; var Data: TMSCBlock): HAL_StatusTypeDef;
function MSC_WriteBlock(Lun: Byte; LBA: LongWord; constref Data: TMSCBlock): HAL_StatusTypeDef;

implementation

function MSC_BlockCount(Lun: Byte): LongWord;
begin
  Result := NorBlocks(Lun);
end;

function MSC_WriteProtected(Lun: Byte): Boolean;
begin
  Result := True;
end;

function MSC_Inquiry(Lun: Byte; var Reply: TMSCInquiry): Boolean;
const
  Vendor: string[8] = 'WeAct   ';
  Product: array[0..1] of string[16] = ('SPI MSC         ', 'QSPI MSC        ');
  Revision: string[4] = '0.01';
begin
  if Lun > MSC_MaxLun then Exit(False);
  Reply := Default(TMSCInquiry);
  Reply[1] := 0; { NOR chips are soldered to the PCB. }
  Reply[2] := 2;
  Reply[3] := 2;
  Reply[4] := SizeOf(Reply)-5;
  Move(Vendor[1], Reply[8], 8);
  Move(Product[Lun][1], Reply[16], 16);
  Move(Revision[1], Reply[32], 4);
  Result := True;
end;

function MSC_ReadCapacity10(Lun: Byte; var Reply: TMSCCapacity10): Boolean;
var
  Count, I: LongWord;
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
  Result := NorRead(Lun,LBA,Data);
end;

function MSC_WriteBlock(Lun: Byte; LBA: LongWord; constref Data: TMSCBlock): HAL_StatusTypeDef;
begin
  Result := HAL_ERROR;
end;

end.
