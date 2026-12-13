{ STM32H7 HAL TIM extension subset. Copyright (c) STMicroelectronics. BSD-3-Clause. }
unit stm32h7xx_hal_tim_ex;
{$mode objfpc}{$H-}

interface

uses stm32h7xx_hal_def, stm32h7xx_hal_tim;

type
  TIM_MasterConfigTypeDef = record
    MasterOutputTrigger, MasterOutputTrigger2, MasterSlaveMode: LongWord;
  end;
  PTIM_MasterConfigTypeDef = ^TIM_MasterConfigTypeDef;
  TIM_BreakDeadTimeConfigTypeDef = record
    OffStateRunMode, OffStateIDLEMode, LockLevel, DeadTime, BreakState,
    BreakPolarity, BreakFilter, Break2State, Break2Polarity, Break2Filter,
    AutomaticOutput: LongWord;
  end;
  PTIM_BreakDeadTimeConfigTypeDef = ^TIM_BreakDeadTimeConfigTypeDef;

const
  TIM_TRGO_RESET = 0;
  TIM_TRGO2_RESET = 0;
  TIM_MASTERSLAVEMODE_DISABLE = 0;
  TIM_OSSR_DISABLE = 0;
  TIM_OSSI_DISABLE = 0;
  TIM_LOCKLEVEL_OFF = 0;
  TIM_BREAK_DISABLE = 0;
  TIM_BREAKPOLARITY_HIGH = 1 shl 13;
  TIM_BREAK2_DISABLE = 0;
  TIM_BREAK2POLARITY_HIGH = 1 shl 25;
  TIM_AUTOMATICOUTPUT_DISABLE = 0;

function HAL_TIMEx_MasterConfigSynchronization(htim: PTIM_HandleTypeDef;
  sMasterConfig: PTIM_MasterConfigTypeDef): HAL_StatusTypeDef;
function HAL_TIMEx_ConfigBreakDeadTime(htim: PTIM_HandleTypeDef;
  sBreakDeadTimeConfig: PTIM_BreakDeadTimeConfigTypeDef): HAL_StatusTypeDef;
function HAL_TIMEx_PWMN_Start(htim: PTIM_HandleTypeDef; Channel: LongWord): HAL_StatusTypeDef;

implementation

uses stm32h743xx;

const
  TIM_CR2_MMS = 7 shl 4;
  TIM_CR2_MMS2 = 15 shl 20;
  TIM_SMCR_MSM = 1 shl 7;
  TIM_BDTR_MOE = 1 shl 15;

function HAL_TIMEx_MasterConfigSynchronization(htim: PTIM_HandleTypeDef;
  sMasterConfig: PTIM_MasterConfigTypeDef): HAL_StatusTypeDef;
begin
  if (htim = nil) or (htim^.Instance <> TIM1) or not htim^.Initialized or
     (sMasterConfig = nil) then
    Exit(HAL_ERROR);
  with sMasterConfig^ do
    if (MasterOutputTrigger or MasterOutputTrigger2 or MasterSlaveMode) <> 0 then
      Exit(HAL_ERROR);
  MODIFY_REG(htim^.Instance + TIM_CR2, TIM_CR2_MMS or TIM_CR2_MMS2, 0);
  MODIFY_REG(htim^.Instance + TIM_SMCR, TIM_SMCR_MSM, 0);
  Result := HAL_OK;
end;

function HAL_TIMEx_ConfigBreakDeadTime(htim: PTIM_HandleTypeDef;
  sBreakDeadTimeConfig: PTIM_BreakDeadTimeConfigTypeDef): HAL_StatusTypeDef;
begin
  if (htim = nil) or (htim^.Instance <> TIM1) or not htim^.Initialized or
     (sBreakDeadTimeConfig = nil) then
    Exit(HAL_ERROR);
  with sBreakDeadTimeConfig^ do
  begin
    if (BreakPolarity <> TIM_BREAKPOLARITY_HIGH) or
       (Break2Polarity <> TIM_BREAK2POLARITY_HIGH) or
       ((OffStateRunMode or OffStateIDLEMode or LockLevel or DeadTime or BreakState or
         BreakFilter or Break2State or Break2Filter or AutomaticOutput) <> 0) then
      Exit(HAL_ERROR);
    WRITE_REG(htim^.Instance + TIM_BDTR, BreakPolarity or Break2Polarity);
  end;
  Result := HAL_OK;
end;

function HAL_TIMEx_PWMN_Start(htim: PTIM_HandleTypeDef; Channel: LongWord): HAL_StatusTypeDef;
var
  base: PtrUInt;
begin
  if (htim = nil) or (htim^.Instance <> TIM1) or not htim^.Initialized or
     (Channel <> TIM_CHANNEL_2) or not htim^.ChannelNReady then
    Exit(HAL_ERROR);
  base := htim^.Instance;
  if (READ_REG(base + TIM_SMCR) and TIM_SMCR_SMS) <> 0 then
    Exit(HAL_ERROR);
  htim^.ChannelNReady := False;
  MODIFY_REG(base + TIM_CCER, 0, TIM_CCER_CC2NE);
  MODIFY_REG(base + TIM_BDTR, 0, TIM_BDTR_MOE);
  MODIFY_REG(base + TIM_CR1, 0, TIM_CR1_CEN);
  Result := HAL_OK;
end;

end.
