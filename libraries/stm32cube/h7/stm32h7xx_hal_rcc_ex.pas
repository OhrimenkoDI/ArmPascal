{ STM32H7 HAL RCC extension subset. Copyright (c) STMicroelectronics. BSD-3-Clause. }
unit stm32h7xx_hal_rcc_ex;
{$mode objfpc}{$H-}

interface

uses stm32h7xx_hal_def;

type
  RCC_PeriphCLKInitTypeDef = record
    PeriphClockSelection: QWord;
    RngClockSelection: LongWord;
    RTCClockSelection, QspiClockSelection: LongWord;
    Spi45ClockSelection: LongWord;
  end;
  PRCC_PeriphCLKInitTypeDef = ^RCC_PeriphCLKInitTypeDef;

const
  RCC_PERIPHCLK_SPI45 = QWord(1) shl 13;
  RCC_PERIPHCLK_SPI4 = RCC_PERIPHCLK_SPI45;
  RCC_PERIPHCLK_RNG = QWord(1) shl 17;
  RCC_PERIPHCLK_RTC = QWord(1) shl 22;
  RCC_PERIPHCLK_QSPI = QWord(1) shl 25;
  RCC_RNGCLKSOURCE_HSI48 = 0;
  RCC_QSPICLKSOURCE_D1HCLK = 0;
  RCC_SPI45CLKSOURCE_D2PCLK1 = 0;

function HAL_RCCEx_PeriphCLKConfig(PeriphClkInit: PRCC_PeriphCLKInitTypeDef): HAL_StatusTypeDef;

implementation

uses stm32h743xx, stm32h7xx_hal_rcc;

function HAL_RCCEx_PeriphCLKConfig(PeriphClkInit: PRCC_PeriphCLKInitTypeDef): HAL_StatusTypeDef;
var
  clocks: QWord;
  backup: LongWord;
begin
  if PeriphClkInit = nil then
    Exit(HAL_ERROR);
  clocks := PeriphClkInit^.PeriphClockSelection;
  if (clocks = 0) or ((clocks and not (RCC_PERIPHCLK_RNG or RCC_PERIPHCLK_RTC or
     RCC_PERIPHCLK_QSPI or RCC_PERIPHCLK_SPI45)) <> 0) then
    Exit(HAL_ERROR);
  if ((clocks and RCC_PERIPHCLK_RNG) <> 0) and
     (PeriphClkInit^.RngClockSelection <> RCC_RNGCLKSOURCE_HSI48) then
    Exit(HAL_ERROR);
  if ((clocks and RCC_PERIPHCLK_QSPI) <> 0) and
     (PeriphClkInit^.QspiClockSelection <> RCC_QSPICLKSOURCE_D1HCLK) then
    Exit(HAL_ERROR);
  if ((clocks and RCC_PERIPHCLK_SPI45) <> 0) and
     (PeriphClkInit^.Spi45ClockSelection <> RCC_SPI45CLKSOURCE_D2PCLK1) then
    Exit(HAL_ERROR);
  if (clocks and RCC_PERIPHCLK_RTC) <> 0 then
  begin
    backup := READ_REG(RCC_BDCR);
    { Leave an existing calendar intact when RTCSEL already uses a different source. }
    if (PeriphClkInit^.RTCClockSelection <> RCC_RTCCLKSOURCE_LSE) or
       ((READ_REG(PWR_CR1) and $100) = 0) or ((backup and 2) = 0) or
       ((backup and $300) <> 0) and ((backup and $300) <> RCC_RTCCLKSOURCE_LSE) then
      Exit(HAL_ERROR);
    MODIFY_REG(RCC_BDCR, $300, RCC_RTCCLKSOURCE_LSE);
  end;
  if (clocks and RCC_PERIPHCLK_RNG) <> 0 then
    MODIFY_REG(RCC_D2CCIP2R, $300, PeriphClkInit^.RngClockSelection);
  if (clocks and RCC_PERIPHCLK_QSPI) <> 0 then
    MODIFY_REG(RCC_D1CCIPR, $30, PeriphClkInit^.QspiClockSelection);
  if (clocks and RCC_PERIPHCLK_SPI45) <> 0 then
    MODIFY_REG(RCC_D2CCIP1R, 7 shl 16, PeriphClkInit^.Spi45ClockSelection);
  Result := HAL_OK;
end;

end.
