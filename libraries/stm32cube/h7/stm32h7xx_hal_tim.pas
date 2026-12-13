{ STM32H7 HAL TIM subset. Copyright (c) STMicroelectronics. BSD-3-Clause. }
unit stm32h7xx_hal_tim;
{$mode objfpc}{$H-}

interface

uses stm32h7xx_hal_def;

type
  TIM_Base_InitTypeDef = record
    Prescaler, CounterMode, Period, ClockDivision, RepetitionCounter,
    AutoReloadPreload: LongWord;
  end;
  TIM_OC_InitTypeDef = record
    OCMode, Pulse, OCPolarity, OCNPolarity, OCFastMode, OCIdleState, OCNIdleState: LongWord;
  end;
  PTIM_OC_InitTypeDef = ^TIM_OC_InitTypeDef;
  TIM_HandleTypeDef = record
    Instance: PtrUInt;
    Init: TIM_Base_InitTypeDef;
    Initialized, ChannelNReady: Boolean;
  end;
  PTIM_HandleTypeDef = ^TIM_HandleTypeDef;
  TIM_MspProc = procedure(htim: PTIM_HandleTypeDef);

const
  TIM1 = $40010000;
  TIM_COUNTERMODE_UP = 0;
  TIM_CLOCKDIVISION_DIV1 = 0;
  TIM_AUTORELOAD_PRELOAD_DISABLE = 0;
  TIM_OCMODE_PWM1 = $60;
  TIM_OCPOLARITY_HIGH = 0;
  TIM_OCNPOLARITY_LOW = 8;
  TIM_OCFAST_DISABLE = 0;
  TIM_OCIDLESTATE_RESET = 0;
  TIM_OCNIDLESTATE_RESET = 0;
  TIM_CHANNEL_2 = 4;

  TIM_CR1 = $00;
  TIM_CR2 = $04;
  TIM_SMCR = $08;
  TIM_EGR = $14;
  TIM_CCMR1 = $18;
  TIM_CCER = $20;
  TIM_PSC = $28;
  TIM_ARR = $2C;
  TIM_RCR = $30;
  TIM_CCR2 = $38;
  TIM_BDTR = $44;
  TIM_CR1_CEN = 1;
  TIM_SMCR_SMS = $10007;
  TIM_CCER_CC2NE = 1 shl 6;

var
  HAL_TIM_PWM_MspInitHook: TIM_MspProc;

function HAL_TIM_PWM_Init(htim: PTIM_HandleTypeDef): HAL_StatusTypeDef;
function HAL_TIM_PWM_ConfigChannel(htim: PTIM_HandleTypeDef; sConfig: PTIM_OC_InitTypeDef;
  Channel: LongWord): HAL_StatusTypeDef;
function __HAL_TIM_SetCompare(htim: PTIM_HandleTypeDef; Channel, Compare: LongWord): HAL_StatusTypeDef;
function __HAL_TIM_GetCompare(htim: PTIM_HandleTypeDef; Channel: LongWord): LongWord;

implementation

uses stm32h743xx;

const
  TIM_CR1_DIR_CMS_ARPE_CKD = $3F0;
  TIM_EGR_UG = 1;
  TIM_CCMR1_CC2S = 3 shl 8;
  TIM_CCMR1_OC2FE = 1 shl 10;
  TIM_CCMR1_OC2PE = 1 shl 11;
  TIM_CCMR1_OC2M = (7 shl 12) or (1 shl 24);
  TIM_CCER_CC2E = 1 shl 4;
  TIM_CCER_CC2 = $F0;
  TIM_CR2_OIS2_OIS2N = 3 shl 10;

function HAL_TIM_PWM_Init(htim: PTIM_HandleTypeDef): HAL_StatusTypeDef;
var
  base: PtrUInt;
begin
  if (htim = nil) or (htim^.Instance <> TIM1) then
    Exit(HAL_ERROR);
  with htim^.Init do
    if (Prescaler > $FFFF) or (Period > $FFFF) or (RepetitionCounter > $FFFF) or
       ((CounterMode or ClockDivision or AutoReloadPreload) <> 0) then
      Exit(HAL_ERROR);
  if not htim^.Initialized and Assigned(HAL_TIM_PWM_MspInitHook) then
    HAL_TIM_PWM_MspInitHook(htim);
  base := htim^.Instance;
  MODIFY_REG(base + TIM_CR1, TIM_CR1_DIR_CMS_ARPE_CKD, 0);
  WRITE_REG(base + TIM_ARR, htim^.Init.Period);
  WRITE_REG(base + TIM_PSC, htim^.Init.Prescaler);
  WRITE_REG(base + TIM_RCR, htim^.Init.RepetitionCounter);
  WRITE_REG(base + TIM_EGR, TIM_EGR_UG);
  htim^.Initialized := True;
  htim^.ChannelNReady := False;
  Result := HAL_OK;
end;

function HAL_TIM_PWM_ConfigChannel(htim: PTIM_HandleTypeDef; sConfig: PTIM_OC_InitTypeDef;
  Channel: LongWord): HAL_StatusTypeDef;
var
  base: PtrUInt;
begin
  if (htim = nil) or (htim^.Instance <> TIM1) or not htim^.Initialized or
     (sConfig = nil) or (Channel <> TIM_CHANNEL_2) then
    Exit(HAL_ERROR);
  with sConfig^ do
    if (OCMode <> TIM_OCMODE_PWM1) or (Pulse > $FFFF) or
       (OCNPolarity <> TIM_OCNPOLARITY_LOW) or
       ((OCPolarity or OCFastMode or OCIdleState or OCNIdleState) <> 0) then
      Exit(HAL_ERROR);
  base := htim^.Instance;
  MODIFY_REG(base + TIM_CCER, TIM_CCER_CC2E, 0);
  MODIFY_REG(base + TIM_CR2, TIM_CR2_OIS2_OIS2N, 0);
  MODIFY_REG(base + TIM_CCMR1, TIM_CCMR1_CC2S or TIM_CCMR1_OC2M, sConfig^.OCMode shl 8);
  WRITE_REG(base + TIM_CCR2, sConfig^.Pulse);
  MODIFY_REG(base + TIM_CCER, TIM_CCER_CC2, sConfig^.OCNPolarity shl 4);
  MODIFY_REG(base + TIM_CCMR1, TIM_CCMR1_OC2FE, TIM_CCMR1_OC2PE);
  htim^.ChannelNReady := True;
  Result := HAL_OK;
end;

function __HAL_TIM_SetCompare(htim: PTIM_HandleTypeDef; Channel, Compare: LongWord): HAL_StatusTypeDef;
begin
  if (htim = nil) or (htim^.Instance <> TIM1) or not htim^.Initialized or
     (Channel <> TIM_CHANNEL_2) or (Compare > $FFFF) then
    Exit(HAL_ERROR);
  WRITE_REG(htim^.Instance + TIM_CCR2, Compare);
  Result := HAL_OK;
end;

function __HAL_TIM_GetCompare(htim: PTIM_HandleTypeDef; Channel: LongWord): LongWord;
begin
  { A 16-bit TIM1 CCR2 can never return this invalid-channel sentinel. }
  if (htim = nil) or (htim^.Instance <> TIM1) or not htim^.Initialized or
     (Channel <> TIM_CHANNEL_2) then
    Exit($FFFFFFFF);
  Result := READ_REG(htim^.Instance + TIM_CCR2);
end;

end.
