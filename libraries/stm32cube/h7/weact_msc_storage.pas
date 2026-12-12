{ Synchronous block layer for WeAct 06-SPIFlash_Test. Call from one polling loop.
  Initializing a LUN does not grant writes. Never attach a live XIP volume. }
unit weact_msc_storage;
{$mode objfpc}{$H-}

interface

uses stm32h7xx_hal_def;

const
  MSC_SPI = 0;
  MSC_QSPI = 1;
  MSC_MaxLun = MSC_QSPI;
  MSC_BlockSize = 4096;

type
  TMSCBlock = array[0..MSC_BlockSize-1] of Byte;
  TMSCCapacity10 = array[0..7] of Byte;
  TMSCInquiry = array[0..35] of Byte;

function MSC_Init(Lun: Byte; Writable: Boolean = False): HAL_StatusTypeDef;
function MSC_BlockCount(Lun: Byte): LongWord;
function MSC_WriteProtected(Lun: Byte): Boolean;
function MSC_Inquiry(Lun: Byte; var Reply: TMSCInquiry): Boolean;
function MSC_ReadCapacity10(Lun: Byte; var Reply: TMSCCapacity10): Boolean;
function MSC_ValidRange(Lun: Byte; LBA, Count: LongWord): Boolean;
function MSC_ReadBlock(Lun: Byte; LBA: LongWord; var Data: TMSCBlock): HAL_StatusTypeDef;
function MSC_WriteBlock(Lun: Byte; LBA: LongWord; constref Data: TMSCBlock): HAL_StatusTypeDef;

implementation

uses w25qxx_spi1, w25qxx_qspi;

var
  Blocks: array[0..MSC_MaxLun] of LongWord;
  WriteAccess: array[0..MSC_MaxLun] of Boolean;

function MSC_Init(Lun: Byte; Writable: Boolean): HAL_StatusTypeDef;
var
  Size: LongWord;
begin
  if Lun > MSC_MaxLun then Exit(HAL_ERROR);
  Blocks[Lun] := 0;
  WriteAccess[Lun] := False;
  if Lun = MSC_SPI then
  begin
    Result := W25Q_SPI_Init;
    if Result <> HAL_OK then Exit;
    Size := W25Q_SPI_Capacity;
    if (Size < $100000) or (Size > $1000000) or
       ((Size and (Size-1)) <> 0) then Exit(HAL_ERROR);
  end
  else
  begin
    Result := w25qxx_Init(True);
    if Result <> HAL_OK then Exit;
    Size := w25qxx_Capacity;
    if (Size <> $800000) and (Size <> $1000000) then Exit(HAL_ERROR);
  end;
  Blocks[Lun] := Size div MSC_BlockSize;
  WriteAccess[Lun] := Writable;
end;

function MSC_BlockCount(Lun: Byte): LongWord;
begin
  if Lun > MSC_MaxLun then Exit(0);
  Result := Blocks[Lun];
end;

function MSC_WriteProtected(Lun: Byte): Boolean;
begin
  if Lun > MSC_MaxLun then Exit(True);
  Result := not WriteAccess[Lun];
end;

function MSC_Inquiry(Lun: Byte; var Reply: TMSCInquiry): Boolean;
const
  Vendor: string[8] = 'WeAct   ';
  Product: array[0..1] of string[16] = ('SPI MSC         ', 'QSPI MSC        ');
  Revision: string[4] = '0.01';
begin
  if Lun > MSC_MaxLun then Exit(False);
  Reply := Default(TMSCInquiry);
  Reply[1] := $80;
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

function MSC_ValidRange(Lun: Byte; LBA, Count: LongWord): Boolean;
var
  Limit: LongWord;
begin
  Limit := MSC_BlockCount(Lun);
  if (Count = 0) or (LBA >= Limit) then Exit(False);
  Result := Count <= LongWord(Limit-LBA);
end;

function ReadAt(Lun: Byte; Address: LongWord; Data: PByte; Count: LongWord): HAL_StatusTypeDef;
begin
  if Lun = MSC_SPI then Result := W25Q_SPI_Read(Data, Address, Count)
  else Result := W25qxx_Read(Data, Address, Count);
end;

function MSC_ReadBlock(Lun: Byte; LBA: LongWord; var Data: TMSCBlock): HAL_StatusTypeDef;
begin
  if not MSC_ValidRange(Lun, LBA, 1) then Exit(HAL_ERROR);
  Result := ReadAt(Lun, LBA*MSC_BlockSize, @Data[0], MSC_BlockSize);
end;

function MSC_WriteBlock(Lun: Byte; LBA: LongWord; constref Data: TMSCBlock): HAL_StatusTypeDef;
var
  Address, Offset, I: LongWord;
  Check: array[0..255] of Byte;
begin
  if MSC_WriteProtected(Lun) or not MSC_ValidRange(Lun, LBA, 1) then Exit(HAL_ERROR);
  Address := LBA*MSC_BlockSize;
  if Lun = MSC_SPI then
  begin
    Result := W25Q_SPI_EraseSector(Address);
    if Result = HAL_OK then Result := W25Q_SPI_WriteNoCheck(@Data[0], Address, MSC_BlockSize);
  end
  else
  begin
    Result := W25qxx_EraseSector(Address);
    if Result = HAL_OK then Result := W25qxx_WriteNoCheck(@Data[0], Address, MSC_BlockSize);
  end;
  if Result <> HAL_OK then Exit;
  Offset := 0;
  repeat
    Result := ReadAt(Lun, Address+Offset, @Check[0], SizeOf(Check));
    if Result <> HAL_OK then Exit;
    for I := 0 to High(Check) do
      if Check[I] <> Data[Offset+I] then Exit(HAL_ERROR);
    Inc(Offset, SizeOf(Check));
  until Offset = MSC_BlockSize;
end;

end.
