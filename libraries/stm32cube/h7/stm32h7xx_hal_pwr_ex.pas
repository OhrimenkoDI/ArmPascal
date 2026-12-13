{ STM32H7 HAL PWR extension subset. Copyright (c) STMicroelectronics. BSD-3-Clause. }
unit stm32h7xx_hal_pwr_ex;
{$mode objfpc}{$H-}

interface

uses stm32h7xx_hal_def;

type
  PWREx_WakeupPinTypeDef = record
    WakeUpPin, PinPolarity, PinPull: LongWord;
  end;
  PPWREx_WakeupPinTypeDef = ^PWREx_WakeupPinTypeDef;

const
  PWR_LDO_SUPPLY = $02;
  PWR_WAKEUP_FLAG4 = $08;
  PWR_PIN_POLARITY_LOW = 1;
  PWR_PIN_PULL_DOWN = 2;

function HAL_PWREx_ConfigSupply(SupplySource: LongWord): HAL_StatusTypeDef;
function HAL_PWREx_GetWakeupFlag(WakeUpFlag: LongWord): LongWord;
function HAL_PWREx_ClearWakeupFlag(WakeUpFlag: LongWord): HAL_StatusTypeDef;
procedure HAL_PWREx_EnableWakeUpPin(sPinParams: PPWREx_WakeupPinTypeDef);

implementation

uses stm32h743xx, stm32h7xx_hal, stm32h7xx_hal_pwr;

function HAL_PWREx_ConfigSupply(SupplySource: LongWord): HAL_StatusTypeDef;
var
  tickstart, cr3: LongWord;
begin
  if SupplySource <> PWR_LDO_SUPPLY then
    Exit(HAL_ERROR);
  cr3 := READ_REG(PWR_CR3);
  if (cr3 and 4) <> 0 then
    WRITE_REG(PWR_CR3, (cr3 and not LongWord(7)) or SupplySource);
  if (READ_REG(PWR_CR3) and 3) <> SupplySource then
    Exit(HAL_ERROR);
  tickstart := HAL_GetTick;
  while (READ_REG(PWR_CSR1) and $2000) = 0 do
    if LongWord(HAL_GetTick - tickstart) > 1000 then
      Exit(HAL_TIMEOUT);
  Result := HAL_OK;
end;

function HAL_PWREx_GetWakeupFlag(WakeUpFlag: LongWord): LongWord;
begin
  Result := READ_REG(PWR_WKUPFR) and (WakeUpFlag and $3F);
end;

function HAL_PWREx_ClearWakeupFlag(WakeUpFlag: LongWord): HAL_StatusTypeDef;
begin
  if (WakeUpFlag = 0) or ((WakeUpFlag and not LongWord($3F)) <> 0) then
    Exit(HAL_ERROR);
  WRITE_REG(PWR_WKUPCR, WakeUpFlag);
  if HAL_PWREx_GetWakeupFlag(WakeUpFlag) <> 0 then
    Exit(HAL_ERROR);
  Result := HAL_OK;
end;

procedure HAL_PWREx_EnableWakeUpPin(sPinParams: PPWREx_WakeupPinTypeDef);
var
  pinConfig: LongWord;
begin
  if (sPinParams = nil) or (sPinParams^.WakeUpPin <> PWR_WAKEUP_PIN4) or
     (sPinParams^.PinPolarity > 1) or (sPinParams^.PinPull > 2) then
    Exit;
  pinConfig := PWR_WAKEUP_PIN4 or (sPinParams^.PinPolarity shl 11) or
    (sPinParams^.PinPull shl 22);
  MODIFY_REG(PWR_WKUPEPR, PWR_WAKEUP_PIN4 or (1 shl 11) or (3 shl 22), pinConfig);
  MODIFY_REG(EXTI_IMR2, $3F shl 23, PWR_WAKEUP_PIN4 shl 23);
end;

end.
