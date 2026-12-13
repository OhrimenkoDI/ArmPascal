{ STM32H743 bank 1 flashword subset. Copyright (c) STMicroelectronics. BSD-3-Clause. }
unit stm32h7xx_hal_flash;
{$mode objfpc}{$H-}

interface

uses stm32h7xx_hal_def;

const
  FLASH_BANK_1 = 1;
  FLASH_TYPEPROGRAM_FLASHWORD = 1;
  FLASH_BANK1_BASE = $08000000;
  FLASH_SECTOR_SIZE = $20000;
  FLASH_SECTORS_IN_BANK = 8;
  FLASH_CR1 = $5200200C;
  FLASH_CR_LOCK = $01;
  FLASH_CR_SER = $04;
  FLASH_CR_START = $80;
  FLASH_CR_PSIZE = $30;
  FLASH_CR_SNB = $700;
  FLASH_TIMEOUT_VALUE = 50000;

function HAL_FLASH_Unlock: HAL_StatusTypeDef;
function HAL_FLASH_Lock: HAL_StatusTypeDef;
function HAL_FLASH_Program(TypeProgram, FlashAddress, DataAddress: LongWord): HAL_StatusTypeDef;
function FLASH_WaitForLastOperation(Timeout, Bank: LongWord): HAL_StatusTypeDef;
function HAL_FLASH_GetError: LongWord;

implementation

uses stm32h743xx, core_cm7, stm32h7xx_hal;

const
  FLASH_KEYR1 = $52002004;
  FLASH_SR1 = $52002010;
  FLASH_CCR1 = $52002014;
  FLASH_KEY1 = $45670123;
  FLASH_KEY2 = $CDEF89AB;
  FLASH_CR_PG = $02;
  FLASH_SR_QW = $04;
  FLASH_SR_EOP = $10000;
  FLASH_FLAG_ALL_ERRORS_BANK1 = $07EE0000;

var
  ErrorCode: LongWord;

function HAL_FLASH_Unlock: HAL_StatusTypeDef;
begin
  if (READ_REG(FLASH_CR1) and FLASH_CR_LOCK) <> 0 then
  begin
    WRITE_REG(FLASH_KEYR1, FLASH_KEY1);
    WRITE_REG(FLASH_KEYR1, FLASH_KEY2);
    if (READ_REG(FLASH_CR1) and FLASH_CR_LOCK) <> 0 then
      Exit(HAL_ERROR);
  end;
  Result := HAL_OK;
end;

function HAL_FLASH_Lock: HAL_StatusTypeDef;
begin
  MODIFY_REG(FLASH_CR1, 0, FLASH_CR_LOCK);
  if (READ_REG(FLASH_CR1) and FLASH_CR_LOCK) = 0 then
    Exit(HAL_ERROR);
  Result := HAL_OK;
end;

function HAL_FLASH_GetError: LongWord;
begin
  Result := ErrorCode;
end;

function FLASH_WaitForLastOperation(Timeout, Bank: LongWord): HAL_StatusTypeDef;
var
  tickstart, status: LongWord;
begin
  if Bank <> FLASH_BANK_1 then
    Exit(HAL_ERROR);
  tickstart := HAL_GetTick;
  while (READ_REG(FLASH_SR1) and FLASH_SR_QW) <> 0 do
    if (Timeout <> HAL_MAX_DELAY) and
       ((Timeout = 0) or (LongWord(HAL_GetTick - tickstart) > Timeout)) then
      Exit(HAL_TIMEOUT);
  status := READ_REG(FLASH_SR1) and (FLASH_FLAG_ALL_ERRORS_BANK1 or FLASH_SR_EOP);
  if status <> 0 then
    WRITE_REG(FLASH_CCR1, status);
  ErrorCode := status and FLASH_FLAG_ALL_ERRORS_BANK1;
  if ErrorCode <> 0 then
    Exit(HAL_ERROR);
  Result := HAL_OK;
end;

function HAL_FLASH_Program(TypeProgram, FlashAddress, DataAddress: LongWord): HAL_StatusTypeDef;
var
  Offset: LongWord;
begin
  if (TypeProgram <> FLASH_TYPEPROGRAM_FLASHWORD) or ((FlashAddress and 31) <> 0) or
     (FlashAddress < FLASH_BANK1_BASE) or
     (FlashAddress >= FLASH_BANK1_BASE + FLASH_SECTOR_SIZE * FLASH_SECTORS_IN_BANK) or
     (DataAddress = 0) or ((DataAddress and 3) <> 0) or
     ((READ_REG(FLASH_CR1) and FLASH_CR_LOCK) <> 0) then
    Exit(HAL_ERROR);
  Result := FLASH_WaitForLastOperation(FLASH_TIMEOUT_VALUE, FLASH_BANK_1);
  if Result <> HAL_OK then
    Exit;
  MODIFY_REG(FLASH_CR1, 0, FLASH_CR_PG);
  __ISB;
  __DSB;
  for Offset := 0 to 7 do
    WRITE_REG(FlashAddress + Offset * 4, READ_REG(DataAddress + Offset * 4));
  __ISB;
  __DSB;
  Result := FLASH_WaitForLastOperation(FLASH_TIMEOUT_VALUE, FLASH_BANK_1);
  MODIFY_REG(FLASH_CR1, FLASH_CR_PG, 0);
end;

end.
