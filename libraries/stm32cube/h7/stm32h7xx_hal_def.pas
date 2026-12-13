{ STM32H7 HAL subset. Copyright (c) STMicroelectronics. BSD-3-Clause. }
unit stm32h7xx_hal_def;
{$mode objfpc}{$H-}

interface

type
  HAL_StatusTypeDef = LongWord;

const
  HAL_OK = 0;
  HAL_ERROR = 1;
  HAL_BUSY = 2;
  HAL_TIMEOUT = 3;
  HAL_MAX_DELAY = $FFFFFFFF;
  HAL_UNLOCKED = 0;
  HAL_LOCKED = 1;

implementation
end.
