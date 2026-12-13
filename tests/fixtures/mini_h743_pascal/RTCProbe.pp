program RTCProbe;
{$mode objfpc}{$H-}

uses stm32h743xx, stm32h7xx_hal, stm32h7xx_hal_def, stm32h7xx_hal_pwr,
  stm32h7xx_hal_rcc, stm32h7xx_hal_rcc_ex, stm32h7xx_hal_rtc, stm32h7xx_hal_rtc_ex;

var
  hrtc: RTC_HandleTypeDef;
  sTime: RTC_TimeTypeDef;
  sDate: RTC_DateTypeDef;
  osc: RCC_OscInitTypeDef;
  clocks: RCC_ClkInitTypeDef;
  peripheral: RCC_PeriphCLKInitTypeDef;
  Results: array[0..17] of LongWord; public name 'RTCProbeResult';

begin
  HAL_Init;
  HAL_PWR_EnableBkUpAccess;
  __HAL_RCC_LSEDRIVE_CONFIG(RCC_LSEDRIVE_LOW);
  osc.OscillatorType := RCC_OSCILLATORTYPE_HSE or RCC_OSCILLATORTYPE_LSE;
  osc.HSEState := RCC_HSE_ON;
  osc.LSEState := RCC_LSE_ON;
  with osc.PLL do
  begin
    PLLState := RCC_PLL_ON;
    PLLSource := RCC_PLLSOURCE_HSE;
    PLLM := 5;
    PLLN := 96;
    PLLP := 2;
    PLLQ := 1;
    PLLR := 2;
    PLLRGE := RCC_PLL1VCIRANGE_2;
    PLLVCOSEL := RCC_PLL1VCOWIDE;
  end;
  Results[13] := HAL_RCC_OscConfig(@osc);
  clocks.ClockType := RCC_CLOCKTYPE_SYSCLK or RCC_CLOCKTYPE_HCLK or
    RCC_CLOCKTYPE_D1PCLK1 or RCC_CLOCKTYPE_PCLK1 or RCC_CLOCKTYPE_PCLK2 or RCC_CLOCKTYPE_D3PCLK1;
  clocks.SYSCLKSource := RCC_SYSCLKSOURCE_PLLCLK;
  clocks.AHBCLKDivider := RCC_HCLK_DIV2;
  Results[14] := HAL_RCC_ClockConfig(@clocks, FLASH_LATENCY_1);
  peripheral.PeriphClockSelection := RCC_PERIPHCLK_RTC or RCC_PERIPHCLK_QSPI;
  peripheral.RTCClockSelection := RCC_RTCCLKSOURCE_LSE;
  peripheral.QspiClockSelection := RCC_QSPICLKSOURCE_D1HCLK;
  Results[15] := HAL_RCCEx_PeriphCLKConfig(@peripheral);
  __HAL_RCC_RTC_ENABLE;
  Results[16] := READ_REG(RCC_BDCR);
  { A different already-selected calendar source must survive unchanged. }
  MODIFY_REG(RCC_BDCR, $300, $200);
  Results[17] := HAL_RCCEx_PeriphCLKConfig(@peripheral);
  hrtc.Instance := RTC;
  hrtc.Init.AsynchPrediv := 127;
  hrtc.Init.SynchPrediv := 255;
  Results[0] := HAL_RTC_Init(@hrtc);
  sTime.Hours := $23;
  sTime.Minutes := $59;
  sTime.Seconds := $17;
  sDate.WeekDay := RTC_WEEKDAY_MONDAY;
  sDate.Month := RTC_MONTH_JUNE;
  sDate.Date := $01;
  sDate.Year := $20;
  Results[1] := HAL_RTC_SetTime(@hrtc, @sTime, RTC_FORMAT_BCD);
  Results[2] := HAL_RTC_SetDate(@hrtc, @sDate, RTC_FORMAT_BCD);
  HAL_RTCEx_BKUPWrite(@hrtc, RTC_BKP_DR1, $32F2);
  Results[3] := HAL_RTCEx_BKUPRead(@hrtc, RTC_BKP_DR1);
  sTime.Minutes := $6A;
  Results[4] := HAL_RTC_SetTime(@hrtc, @sTime, RTC_FORMAT_BCD);
  HAL_RTC_GetTime(@hrtc, @sTime, RTC_FORMAT_BIN);
  HAL_RTC_GetDate(@hrtc, @sDate, RTC_FORMAT_BIN);
  Results[5] := sTime.Hours;
  Results[6] := sTime.Minutes;
  Results[7] := sTime.Seconds;
  Results[8] := sDate.Year;
  Results[9] := sDate.Month;
  Results[10] := sDate.Date;
  Results[11] := sDate.WeekDay;
  Results[12] := $600D0743;
end.
