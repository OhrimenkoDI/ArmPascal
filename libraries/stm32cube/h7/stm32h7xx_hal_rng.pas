{ STM32H7 HAL RNG subset. Copyright (c) STMicroelectronics. BSD-3-Clause. }
unit stm32h7xx_hal_rng;
{$mode objfpc}{$H-}

interface

uses stm32h743xx, stm32h7xx_hal_def;

type
  RNG_InitTypeDef = record
    ClockErrorDetection: LongWord;
  end;
  RNG_HandleTypeDef = record
    Instance: PRNG_TypeDef;
    Init: RNG_InitTypeDef;
    Lock, State, RandomNumber, ErrorCode: LongWord;
  end;
  PRNG_HandleTypeDef = ^RNG_HandleTypeDef;
  RNG_MspInitProc = procedure(hrng: PRNG_HandleTypeDef);

const
  RNG_CED_ENABLE = 0;
  RNG_CED_DISABLE = 1 shl 5;
  HAL_RNG_STATE_RESET = 0;
  HAL_RNG_STATE_READY = 1;
  HAL_RNG_STATE_BUSY = 2;
  HAL_RNG_ERROR_NONE = 0;
  HAL_RNG_ERROR_TIMEOUT = 2;
  HAL_RNG_ERROR_BUSY = 4;

var
  HAL_RNG_MspInitHook: RNG_MspInitProc;

function HAL_RNG_Init(hrng: PRNG_HandleTypeDef): HAL_StatusTypeDef;
function HAL_RNG_GenerateRandomNumber(hrng: PRNG_HandleTypeDef; random32bit: PLongWord): HAL_StatusTypeDef;

implementation

uses stm32h7xx_hal;

const
  RNG_CR_RNGEN = 1 shl 2;
  RNG_SR_DRDY = 1;
  RNG_TIMEOUT_VALUE = 2;

function HAL_RNG_Init(hrng: PRNG_HandleTypeDef): HAL_StatusTypeDef;
begin
  if (hrng = nil) or (hrng^.Instance = nil) then
    Exit(HAL_ERROR);
  if hrng^.State = HAL_RNG_STATE_RESET then
  begin
    hrng^.Lock := HAL_UNLOCKED;
    if Assigned(HAL_RNG_MspInitHook) then
      HAL_RNG_MspInitHook(hrng);
  end;
  hrng^.State := HAL_RNG_STATE_BUSY;
  MODIFY_REG(PtrUInt(@hrng^.Instance^.CR), RNG_CED_DISABLE, hrng^.Init.ClockErrorDetection);
  MODIFY_REG(PtrUInt(@hrng^.Instance^.CR), 0, RNG_CR_RNGEN);
  hrng^.ErrorCode := HAL_RNG_ERROR_NONE;
  hrng^.State := HAL_RNG_STATE_READY;
  Result := HAL_OK;
end;

function HAL_RNG_GenerateRandomNumber(hrng: PRNG_HandleTypeDef; random32bit: PLongWord): HAL_StatusTypeDef;
var
  tickstart: LongWord;
begin
  if (hrng = nil) or (random32bit = nil) then
    Exit(HAL_ERROR);
  if hrng^.Lock = HAL_LOCKED then
    Exit(HAL_BUSY);
  if hrng^.State <> HAL_RNG_STATE_READY then
  begin
    hrng^.ErrorCode := HAL_RNG_ERROR_BUSY;
    Exit(HAL_ERROR);
  end;
  hrng^.Lock := HAL_LOCKED;
  hrng^.State := HAL_RNG_STATE_BUSY;
  tickstart := HAL_GetTick;
  while (READ_REG(PtrUInt(@hrng^.Instance^.SR)) and RNG_SR_DRDY) = 0 do
    if (LongWord(HAL_GetTick - tickstart) > RNG_TIMEOUT_VALUE) and
       ((READ_REG(PtrUInt(@hrng^.Instance^.SR)) and RNG_SR_DRDY) = 0) then
    begin
      hrng^.ErrorCode := HAL_RNG_ERROR_TIMEOUT;
      hrng^.State := HAL_RNG_STATE_READY;
      hrng^.Lock := HAL_UNLOCKED;
      Exit(HAL_ERROR);
    end;
  hrng^.RandomNumber := READ_REG(PtrUInt(@hrng^.Instance^.DR));
  random32bit^ := hrng^.RandomNumber;
  hrng^.State := HAL_RNG_STATE_READY;
  hrng^.Lock := HAL_UNLOCKED;
  Result := HAL_OK;
end;

end.
