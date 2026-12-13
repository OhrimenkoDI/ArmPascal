{ STM32H743 RCC subset. Copyright (c) STMicroelectronics. BSD-3-Clause. }
unit stm32h7xx_hal_rcc;
{$mode objfpc}{$H-}

interface

uses stm32h7xx_hal_def;

type
  RCC_PLLInitTypeDef = record
    PLLState, PLLSource, PLLM, PLLN, PLLP, PLLQ, PLLR: LongWord;
    PLLRGE, PLLVCOSEL, PLLFRACN: LongWord;
  end;
  RCC_OscInitTypeDef = record
    OscillatorType, HSEState, LSEState, HSIState, HSICalibrationValue: LongWord;
    LSIState, CSIState, CSICalibrationValue, HSI48State: LongWord;
    PLL: RCC_PLLInitTypeDef;
  end;
  PRCC_OscInitTypeDef = ^RCC_OscInitTypeDef;
  RCC_ClkInitTypeDef = record
    ClockType, SYSCLKSource, SYSCLKDivider, AHBCLKDivider: LongWord;
    APB3CLKDivider, APB1CLKDivider, APB2CLKDivider, APB4CLKDivider: LongWord;
  end;
  PRCC_ClkInitTypeDef = ^RCC_ClkInitTypeDef;

const
  RCC_OSCILLATORTYPE_HSE = $01;
  RCC_OSCILLATORTYPE_HSI = $02;
  RCC_OSCILLATORTYPE_LSE = $04;
  RCC_OSCILLATORTYPE_HSI48 = $20;
  RCC_HSI_DIV1 = 1;
  RCC_HSICALIBRATION_DEFAULT = $40;
  RCC_HSI48_ON = 1;
  RCC_HSE_ON = 1 shl 16;
  RCC_LSE_ON = 1;
  RCC_LSEDRIVE_LOW = 0;
  RCC_RTCCLKSOURCE_LSE = $100;
  RCC_PLL_ON = 2;
  RCC_PLLSOURCE_HSI = 0;
  RCC_PLLSOURCE_HSE = 2;
  RCC_PLL1VCIRANGE_2 = $08;
  RCC_PLL1VCIRANGE_3 = $0C;
  RCC_PLL1VCOWIDE = 0;
  RCC_CLOCKTYPE_SYSCLK = $01;
  RCC_CLOCKTYPE_HCLK = $02;
  RCC_CLOCKTYPE_D1PCLK1 = $04;
  RCC_CLOCKTYPE_PCLK1 = $08;
  RCC_CLOCKTYPE_PCLK2 = $10;
  RCC_CLOCKTYPE_D3PCLK1 = $20;
  RCC_SYSCLKSOURCE_PLLCLK = 3;
  RCC_SYSCLK_DIV1 = 0;
  RCC_SYSCLK_DIV4 = $900;
  RCC_HCLK_DIV1 = 0;
  RCC_HCLK_DIV2 = $08;
  RCC_APB1_DIV1 = 0;
  RCC_APB2_DIV1 = 0;
  RCC_APB3_DIV1 = 0;
  RCC_APB4_DIV1 = 0;
  RCC_APB1_DIV2 = $40;
  RCC_APB2_DIV2 = $400;
  RCC_APB3_DIV2 = $40;
  RCC_APB4_DIV2 = $40;
  FLASH_LATENCY_0 = 0;
  FLASH_LATENCY_1 = 1;
  RCC_FLAG_PINRST = $96;
  RCC_FLAG_PORRST = $97;
  RCC_FLAG_SFTRST = $98;

function HAL_RCC_OscConfig(RCC_OscInitStruct: PRCC_OscInitTypeDef): HAL_StatusTypeDef;
function HAL_RCC_ClockConfig(RCC_ClkInitStruct: PRCC_ClkInitTypeDef; FLatency: LongWord): HAL_StatusTypeDef;
procedure __HAL_RCC_GPIOE_CLK_ENABLE;
procedure __HAL_RCC_GPIOC_CLK_ENABLE;
procedure __HAL_RCC_GPIOH_CLK_ENABLE;
procedure __HAL_RCC_GPIOA_CLK_ENABLE;
procedure __HAL_RCC_GPIOB_CLK_ENABLE;
procedure __HAL_RCC_GPIOD_CLK_ENABLE;
procedure __HAL_RCC_SYSCFG_CLK_ENABLE;
procedure __HAL_RCC_RNG_CLK_ENABLE;
procedure __HAL_RCC_QSPI_CLK_ENABLE;
procedure __HAL_RCC_QSPI_CLK_DISABLE;
procedure __HAL_RCC_SPI4_CLK_ENABLE;
procedure __HAL_RCC_SPI4_CLK_DISABLE;
procedure __HAL_RCC_TIM1_CLK_ENABLE;
procedure __HAL_RCC_LSEDRIVE_CONFIG(Drive: LongWord);
procedure __HAL_RCC_RTC_ENABLE;
function __HAL_RCC_GET_FLAG(Flag: LongWord): Boolean;
procedure __HAL_RCC_CLEAR_RESET_FLAGS;

implementation

uses stm32h743xx, stm32h7xx_hal, system_stm32h7xx, core_cm7;

const
  RCC_HSICFGR = RCC_BASE + $04;
  RCC_CR_HSIRDY = 1 shl 2;
  RCC_CR_HSI48ON = 1 shl 12;
  RCC_CR_HSI48RDY = 1 shl 13;
  RCC_CR_HSEON = 1 shl 16;
  RCC_CR_HSERDY = 1 shl 17;
  RCC_CR_HSEBYP = 1 shl 18;
  RCC_CR_PLL1ON = 1 shl 24;
  RCC_CR_PLL1RDY = 1 shl 25;
  RCC_CFGR_SWS_MASK = $38;
  RCC_CFGR_SWS_PLL1 = $18;
  RCC_PLLCFGR_PLL1_FIELDS = $0007000F;
  RCC_PLLCFGR_PLL1_OUTPUTS = $00070000;
  AllClocks = $3F;
  HSE_VALUE = 25000000;

function WaitField(Address: PtrUInt; Mask, Value: LongWord; Timeout: LongWord = 2): Boolean;
var
  tickstart: LongWord;
begin
  tickstart := HAL_GetTick;
  repeat
    if (READ_REG(Address) and Mask) = Value then
      Exit(True);
  until LongWord(HAL_GetTick - tickstart) > Timeout;
  Result := False;
end;

function HAL_RCC_OscConfig(RCC_OscInitStruct: PRCC_OscInitTypeDef): HAL_StatusTypeDef;
var
  trim, mask, factors: LongWord;
  PLL: RCC_PLLInitTypeDef;
  ExternalClock, CalendarClock, Clock48: Boolean;
begin
  if RCC_OscInitStruct = nil then
    Exit(HAL_ERROR);
  PLL := RCC_OscInitStruct^.PLL;
  if (PLL.PLLState <> RCC_PLL_ON) or (PLL.PLLP <> 2) or
     (PLL.PLLR <> 2) or
     (PLL.PLLVCOSEL <> RCC_PLL1VCOWIDE) or (PLL.PLLFRACN <> 0) then
    Exit(HAL_ERROR);
  CalendarClock := RCC_OscInitStruct^.OscillatorType = (RCC_OSCILLATORTYPE_HSE or RCC_OSCILLATORTYPE_LSE);
  Clock48 := RCC_OscInitStruct^.OscillatorType = (RCC_OSCILLATORTYPE_HSE or RCC_OSCILLATORTYPE_HSI48);
  ExternalClock := CalendarClock or Clock48 or (RCC_OscInitStruct^.OscillatorType = RCC_OSCILLATORTYPE_HSE);
  if ExternalClock then
  begin
    if (RCC_OscInitStruct^.HSEState <> RCC_HSE_ON) or (PLL.PLLSource <> RCC_PLLSOURCE_HSE) or
       (PLL.PLLM <> 5) or (PLL.PLLN <> 96) or (PLL.PLLRGE <> RCC_PLL1VCIRANGE_2) then
      Exit(HAL_ERROR);
    if CalendarClock then
    begin
      if (RCC_OscInitStruct^.LSEState <> RCC_LSE_ON) or (PLL.PLLQ <> 1) or
         ((READ_REG(PWR_CR1) and $100) = 0) then
        Exit(HAL_ERROR);
    end
    else if Clock48 then
    begin
      if (PLL.PLLQ <> 1) or (RCC_OscInitStruct^.HSI48State <> RCC_HSI48_ON) then
        Exit(HAL_ERROR);
    end
    else if PLL.PLLQ <> 2 then Exit(HAL_ERROR);
  end
  else if (RCC_OscInitStruct^.OscillatorType <> (RCC_OSCILLATORTYPE_HSI or RCC_OSCILLATORTYPE_HSI48)) or
     (RCC_OscInitStruct^.HSIState <> RCC_HSI_DIV1) or
     (RCC_OscInitStruct^.HSI48State <> RCC_HSI48_ON) or
     (RCC_OscInitStruct^.HSICalibrationValue <> RCC_HSICALIBRATION_DEFAULT) or
     (PLL.PLLSource <> RCC_PLLSOURCE_HSI) or (PLL.PLLM <> 4) or
     (PLL.PLLN <> 12) or (PLL.PLLQ <> 2) or (PLL.PLLRGE <> RCC_PLL1VCIRANGE_3) then
    Exit(HAL_ERROR);
  if (READ_REG(RCC_CFGR) and RCC_CFGR_SWS_MASK) = RCC_CFGR_SWS_PLL1 then
    Exit(HAL_ERROR);
  if ExternalClock then
  begin
    MODIFY_REG(RCC_CR, RCC_CR_HSEBYP, RCC_CR_HSEON);
    if not WaitField(RCC_CR, RCC_CR_HSERDY, RCC_CR_HSERDY, 100) then
      Exit(HAL_TIMEOUT);
    if CalendarClock then
    begin
      MODIFY_REG(RCC_BDCR, 1 shl 2, RCC_LSE_ON);
      if not WaitField(RCC_BDCR, 1 shl 1, 1 shl 1, 5000) then
        Exit(HAL_TIMEOUT);
    end;
  end
  else
  begin
    MODIFY_REG(RCC_CR, $18, RCC_HSI_DIV1);
    if not WaitField(RCC_CR, RCC_CR_HSIRDY, RCC_CR_HSIRDY) then
      Exit(HAL_TIMEOUT);
    trim := RCC_OscInitStruct^.HSICalibrationValue;
    mask := $7F000000;
    if (READ_REG($5C001000) and $FFFF0000) < $20000000 then
    begin
      trim := trim shr 1;
      mask := $3F000000;
    end;
    MODIFY_REG(RCC_HSICFGR, mask, trim shl 24);
  end;
  if Clock48 or not ExternalClock then
  begin
    MODIFY_REG(RCC_CR, 0, RCC_CR_HSI48ON);
    if not WaitField(RCC_CR, RCC_CR_HSI48RDY, RCC_CR_HSI48RDY) then
      Exit(HAL_TIMEOUT);
  end;
  MODIFY_REG(RCC_CR, RCC_CR_PLL1ON, 0);
  if not WaitField(RCC_CR, RCC_CR_PLL1RDY, 0) then
    Exit(HAL_TIMEOUT);
  MODIFY_REG(RCC_PLLCKSELR, $3F3, PLL.PLLSource or (PLL.PLLM shl 4));
  factors := (PLL.PLLN - 1) or ((PLL.PLLP - 1) shl 9) or
    ((PLL.PLLQ - 1) shl 16) or ((PLL.PLLR - 1) shl 24);
  WRITE_REG(RCC_PLL1DIVR, factors);
  MODIFY_REG(RCC_PLLCFGR, RCC_PLLCFGR_PLL1_FIELDS,
    RCC_PLLCFGR_PLL1_OUTPUTS or PLL.PLLRGE or PLL.PLLVCOSEL);
  MODIFY_REG(RCC_PLL1FRACR, $FFF8, PLL.PLLFRACN shl 3);
  MODIFY_REG(RCC_PLLCFGR, 0, 1);
  MODIFY_REG(RCC_CR, 0, RCC_CR_PLL1ON);
  if not WaitField(RCC_CR, RCC_CR_PLL1RDY, RCC_CR_PLL1RDY) then
    Exit(HAL_TIMEOUT);
  Result := HAL_OK;
end;

function HAL_RCC_ClockConfig(RCC_ClkInitStruct: PRCC_ClkInitTypeDef; FLatency: LongWord): HAL_StatusTypeDef;
var
  Selection, PllDividers, CoreFrequency: LongWord;
begin
  if RCC_ClkInitStruct = nil then
    Exit(HAL_ERROR);
  Selection := READ_REG(RCC_PLLCKSELR) and $3F3;
  PllDividers := READ_REG(RCC_PLL1DIVR);
  with RCC_ClkInitStruct^ do
  begin
    if (ClockType <> AllClocks) or (SYSCLKSource <> RCC_SYSCLKSOURCE_PLLCLK) or
       ((READ_REG(RCC_CR) and RCC_CR_PLL1RDY) = 0) then
      Exit(HAL_ERROR);
    case Selection of
      $40:
        begin
          if (PllDividers <> $0101020B) or (SYSCLKDivider <> RCC_SYSCLK_DIV4) or
             (AHBCLKDivider <> RCC_HCLK_DIV1) or (APB3CLKDivider <> RCC_APB3_DIV2) or
             (APB1CLKDivider <> RCC_APB1_DIV2) or (APB2CLKDivider <> RCC_APB2_DIV2) or
             (APB4CLKDivider <> RCC_APB4_DIV2) or (FLatency <> FLASH_LATENCY_0) then
            Exit(HAL_ERROR);
          CoreFrequency := (HSI_VALUE div 4) * 12 div 2 div 4;
        end;
      $52:
        begin
          if ((PllDividers <> $0101025F) and (PllDividers <> $0100025F)) or
             (SYSCLKDivider <> RCC_SYSCLK_DIV1) or (AHBCLKDivider <> RCC_HCLK_DIV2) or
             not (((APB3CLKDivider = RCC_APB3_DIV1) and (APB1CLKDivider = RCC_APB1_DIV1) and
                   (APB2CLKDivider = RCC_APB2_DIV1) and (APB4CLKDivider = RCC_APB4_DIV1) and
                   ((FLatency = FLASH_LATENCY_1) or (FLatency = 2))) or
                  ((PllDividers = $0100025F) and (APB3CLKDivider = RCC_APB3_DIV2) and
                   (APB1CLKDivider = RCC_APB1_DIV2) and (APB2CLKDivider = RCC_APB2_DIV2) and
                   (APB4CLKDivider = RCC_APB4_DIV2) and (FLatency = 2))) then
            Exit(HAL_ERROR);
          CoreFrequency := (HSE_VALUE div 5) * 96 div 2;
        end;
    else
      Exit(HAL_ERROR);
    end;
    if FLatency > (READ_REG(FLASH_ACR) and $F) then
    begin
      MODIFY_REG(FLASH_ACR, $F, FLatency);
      if (READ_REG(FLASH_ACR) and $F) <> FLatency then
        Exit(HAL_ERROR);
    end;
    MODIFY_REG(RCC_D1CFGR, $F7F, SYSCLKDivider or AHBCLKDivider or APB3CLKDivider);
    MODIFY_REG(RCC_D2CFGR, $770, APB1CLKDivider or APB2CLKDivider);
    MODIFY_REG(RCC_D3CFGR, $70, APB4CLKDivider);
    MODIFY_REG(RCC_CFGR, $7, SYSCLKSource);
  end;
  if not WaitField(RCC_CFGR, RCC_CFGR_SWS_MASK, RCC_CFGR_SWS_PLL1) then
    Exit(HAL_TIMEOUT);
  MODIFY_REG(FLASH_ACR, $F, FLatency);
  if (READ_REG(FLASH_ACR) and $F) <> FLatency then
    Exit(HAL_ERROR);
  __DSB;
  __ISB;
  SystemCoreClock := CoreFrequency;
  SystemD2Clock := CoreFrequency shr D1CorePrescTable[RCC_ClkInitStruct^.AHBCLKDivider];
  Result := HAL_InitTick(uwTickPrio);
end;

procedure EnableClock(Address: PtrUInt; Mask: LongWord);
begin
  MODIFY_REG(Address, 0, Mask);
  READ_REG(Address);
end;

procedure __HAL_RCC_QSPI_CLK_ENABLE;
begin
  EnableClock(RCC_AHB3ENR, 1 shl 14);
end;

procedure __HAL_RCC_QSPI_CLK_DISABLE;
begin
  MODIFY_REG(RCC_AHB3ENR, 1 shl 14, 0);
end;

procedure __HAL_RCC_SPI4_CLK_ENABLE;
begin
  EnableClock(RCC_APB2ENR, 1 shl 13);
end;

procedure __HAL_RCC_SPI4_CLK_DISABLE;
begin
  MODIFY_REG(RCC_APB2ENR, 1 shl 13, 0);
end;

procedure __HAL_RCC_TIM1_CLK_ENABLE;
begin
  EnableClock(RCC_APB2ENR, 1);
end;

procedure __HAL_RCC_GPIOE_CLK_ENABLE;
begin
  EnableClock(RCC_AHB4ENR, 1 shl 4);
end;

procedure __HAL_RCC_GPIOC_CLK_ENABLE;
begin
  EnableClock(RCC_AHB4ENR, 1 shl 2);
end;

procedure __HAL_RCC_GPIOH_CLK_ENABLE;
begin
  EnableClock(RCC_AHB4ENR, 1 shl 7);
end;

procedure __HAL_RCC_GPIOA_CLK_ENABLE;
begin
  EnableClock(RCC_AHB4ENR, 1);
end;

procedure __HAL_RCC_GPIOB_CLK_ENABLE;
begin
  EnableClock(RCC_AHB4ENR, 1 shl 1);
end;

procedure __HAL_RCC_GPIOD_CLK_ENABLE;
begin
  EnableClock(RCC_AHB4ENR, 1 shl 3);
end;

procedure __HAL_RCC_SYSCFG_CLK_ENABLE;
begin
  EnableClock(RCC_APB4ENR, 1 shl 1);
end;

procedure __HAL_RCC_RNG_CLK_ENABLE;
begin
  EnableClock(RCC_AHB2ENR, 1 shl 6);
end;

procedure __HAL_RCC_LSEDRIVE_CONFIG(Drive: LongWord);
begin
  if (Drive and not LongWord($18)) = 0 then
    if (READ_REG(RCC_BDCR) and RCC_LSE_ON) = 0 then
      MODIFY_REG(RCC_BDCR, $18, Drive);
end;

procedure __HAL_RCC_RTC_ENABLE;
begin
  MODIFY_REG(RCC_BDCR, 0, 1 shl 15);
end;

function __HAL_RCC_GET_FLAG(Flag: LongWord): Boolean;
begin
  Result := (Flag >= RCC_FLAG_PINRST) and (Flag <= RCC_FLAG_SFTRST) and
    ((READ_REG(RCC_RSR) and (LongWord(1) shl (Flag and 31))) <> 0);
end;

procedure __HAL_RCC_CLEAR_RESET_FLAGS;
begin
  MODIFY_REG(RCC_RSR, 0, 1 shl 16);
end;

end.
