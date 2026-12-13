{ STM32H743 sector erase subset. Copyright (c) STMicroelectronics. BSD-3-Clause. }
unit stm32h7xx_hal_flash_ex;
{$mode objfpc}{$H-}

interface

uses stm32h7xx_hal_def;

type
  FLASH_EraseInitTypeDef = record
    TypeErase, Banks, Sector, NbSectors, VoltageRange: LongWord;
  end;
  PFLASH_EraseInitTypeDef = ^FLASH_EraseInitTypeDef;

const
  FLASH_TYPEERASE_SECTORS = 0;
  FLASH_VOLTAGE_RANGE_3 = $20;

function HAL_FLASHEx_Erase(pEraseInit: PFLASH_EraseInitTypeDef;
  SectorError: PLongWord): HAL_StatusTypeDef;

implementation

uses stm32h743xx, stm32h7xx_hal_flash;

function HAL_FLASHEx_Erase(pEraseInit: PFLASH_EraseInitTypeDef;
  SectorError: PLongWord): HAL_StatusTypeDef;
var
  Sector: LongWord;
begin
  if SectorError = nil then
    Exit(HAL_ERROR);
  SectorError^ := High(LongWord);
  if (pEraseInit = nil) or (pEraseInit^.TypeErase <> FLASH_TYPEERASE_SECTORS) or
     (pEraseInit^.Banks <> FLASH_BANK_1) or (pEraseInit^.VoltageRange <> FLASH_VOLTAGE_RANGE_3) or
     (pEraseInit^.Sector >= FLASH_SECTORS_IN_BANK) or (pEraseInit^.NbSectors = 0) or
     (pEraseInit^.NbSectors > FLASH_SECTORS_IN_BANK - pEraseInit^.Sector) or
     ((READ_REG(FLASH_CR1) and FLASH_CR_LOCK) <> 0) then
    Exit(HAL_ERROR);
  Result := FLASH_WaitForLastOperation(FLASH_TIMEOUT_VALUE, FLASH_BANK_1);
  if Result <> HAL_OK then
    Exit;
  for Sector := pEraseInit^.Sector to pEraseInit^.Sector + pEraseInit^.NbSectors - 1 do
  begin
    MODIFY_REG(FLASH_CR1, FLASH_CR_PSIZE or FLASH_CR_SNB,
      FLASH_CR_SER or pEraseInit^.VoltageRange or (Sector shl 8) or FLASH_CR_START);
    Result := FLASH_WaitForLastOperation(FLASH_TIMEOUT_VALUE, FLASH_BANK_1);
    MODIFY_REG(FLASH_CR1, FLASH_CR_SER or FLASH_CR_SNB, 0);
    if Result <> HAL_OK then
    begin
      SectorError^ := Sector;
      Exit;
    end;
  end;
end;

end.
