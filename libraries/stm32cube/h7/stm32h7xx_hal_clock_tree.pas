{ STM32H743 PLL1 system clock configuration from RM0433 and STM32Cube HAL. }
unit stm32h7xx_hal_clock_tree;
{$mode objfpc}{$H-}

interface

uses stm32h7xx_hal_rcc, stm32h7xx_hal_def;

const
  RCC_HSE_BYPASS = RCC_HSE_ON or (1 shl 18);

function HAL_RCC_ConfigurePLL1(const Osc: RCC_OscInitTypeDef): HAL_StatusTypeDef;
function HAL_RCC_ApplyClockTree(const Clocks: RCC_ClkInitTypeDef;
  CoreHz, AhbHz: LongWord): HAL_StatusTypeDef;

implementation

uses stm32h743xx, core_cm7, system_stm32h7xx, stm32h7xx_hal;

const
  HSION = 1;
  HSIRDY = 1 shl 2;
  HSEON = 1 shl 16;
  HSERDY = 1 shl 17;
  HSEBYP = 1 shl 18;
  PLL1ON = 1 shl 24;
  PLL1RDY = 1 shl 25;
  SWS = $38;

function WaitClock(Address: PtrUInt; Mask, Value, Timeout: LongWord): Boolean;
var
  Started: LongWord;
begin
  Started := HAL_GetTick;
  repeat
    if (READ_REG(Address) and Mask) = Value then Exit(True);
  until LongWord(HAL_GetTick - Started) >= Timeout;
  Result := False;
end;

function HAL_RCC_ConfigurePLL1(const Osc: RCC_OscInitTypeDef): HAL_StatusTypeDef;
begin
  if ((READ_REG(RCC_CFGR) and SWS) <> 0) or (Osc.PLL.PLLState <> RCC_PLL_ON) then
    Exit(HAL_ERROR);
  case Osc.PLL.PLLSource of
    RCC_PLLSOURCE_HSI:
      begin
        MODIFY_REG(RCC_CR, $18, HSION);
        if not WaitClock(RCC_CR, HSIRDY, HSIRDY, 100) then Exit(HAL_TIMEOUT);
      end;
    RCC_PLLSOURCE_HSE:
      begin
        if (Osc.HSEState <> RCC_HSE_ON) and (Osc.HSEState <> RCC_HSE_BYPASS) then Exit(HAL_ERROR);
        if ((READ_REG(RCC_CR) xor Osc.HSEState) and HSEBYP) <> 0 then
        begin
          MODIFY_REG(RCC_CR, HSEON, 0);
          if not WaitClock(RCC_CR, HSERDY, 0, 100) then Exit(HAL_TIMEOUT);
        end;
        MODIFY_REG(RCC_CR, HSEBYP, Osc.HSEState);
        if not WaitClock(RCC_CR, HSERDY, HSERDY, 100) then Exit(HAL_TIMEOUT);
      end;
  else
    Exit(HAL_ERROR);
  end;
  if (Osc.OscillatorType and RCC_OSCILLATORTYPE_LSE) <> 0 then
  begin
    if (READ_REG(PWR_CR1) and $100) = 0 then Exit(HAL_ERROR);
    MODIFY_REG(RCC_BDCR, 1 shl 2, RCC_LSE_ON);
    if not WaitClock(RCC_BDCR, 2, 2, 5000) then Exit(HAL_TIMEOUT);
  end;
  MODIFY_REG(RCC_CR, PLL1ON, 0);
  if not WaitClock(RCC_CR, PLL1RDY, 0, 100) then Exit(HAL_TIMEOUT);
  with Osc.PLL do
  begin
    MODIFY_REG(RCC_PLLCKSELR, $3F3, PLLSource or (PLLM shl 4));
    WRITE_REG(RCC_PLL1DIVR, (PLLN - 1) or ((PLLP - 1) shl 9) or
      ((PLLQ - 1) shl 16) or ((PLLR - 1) shl 24));
    { Integer PLL with the P output connected to SYSCLK. }
    MODIFY_REG(RCC_PLLCFGR, $0007000F, $00010000 or PLLRGE);
    MODIFY_REG(RCC_PLL1FRACR, $FFF8, 0);
  end;
  MODIFY_REG(RCC_CR, 0, PLL1ON);
  if not WaitClock(RCC_CR, PLL1RDY, PLL1RDY, 100) then Exit(HAL_TIMEOUT);
  Result := HAL_OK;
end;

function HAL_RCC_ApplyClockTree(const Clocks: RCC_ClkInitTypeDef;
  CoreHz, AhbHz: LongWord): HAL_StatusTypeDef;
const
  FlashFields = $3F;
var
  FlashTiming: LongWord;
begin
  if (CoreHz < 1000000) or (CoreHz > 400000000) or (AhbHz > 200000000) or
     (Clocks.SYSCLKSource <> RCC_SYSCLKSOURCE_PLLCLK) or
     ((READ_REG(RCC_CR) and PLL1RDY) = 0) or ((READ_REG(RCC_CFGR) and SWS) <> 0) then
    Exit(HAL_ERROR);
  { RM0433 VOS1 timings, LATENCY and WRHIGHFREQ. }
  if AhbHz <= 70000000 then FlashTiming := $00
  else if AhbHz <= 140000000 then FlashTiming := $11
  else if AhbHz <= 185000000 then FlashTiming := $12
  else FlashTiming := $22;
  MODIFY_REG(FLASH_ACR, FlashFields, FlashTiming);
  if (READ_REG(FLASH_ACR) and FlashFields) <> FlashTiming then Exit(HAL_ERROR);
  with Clocks do
  begin
    MODIFY_REG(RCC_D1CFGR, $F7F, SYSCLKDivider or AHBCLKDivider or APB3CLKDivider);
    MODIFY_REG(RCC_D2CFGR, $770, APB1CLKDivider or APB2CLKDivider);
    MODIFY_REG(RCC_D3CFGR, $70, APB4CLKDivider);
    MODIFY_REG(RCC_CFGR, $7, SYSCLKSource);
  end;
  if not WaitClock(RCC_CFGR, SWS, $18, 100) then Exit(HAL_TIMEOUT);
  __DSB;
  __ISB;
  SystemCoreClock := CoreHz;
  SystemD2Clock := AhbHz;
  Result := HAL_InitTick(uwTickPrio);
end;

end.
