unit MikroNVICH743;
{$mode objfpc}{$H-}{$R-}{$Q-}
interface
{$ifndef FPC_MCU_STM32H743VI}
{$fatal MikroNVICH743 requires STM32H743VI}
{$endif}
{ External vectors from the ST startup table in compat/data/h743-vectors.json. }
const
  IVT_INT_WWDG = 16;
  IVT_INT_WWDG1 = 16;
  IVT_INT_PVD_AVD = 17;
  IVT_INT_PVD_PVM = 17;
  IVT_INT_TAMP_STAMP = 18;
  IVT_INT_RTC_TAMP_STAMP_CSS_LSE = 18;
  IVT_INT_RTC_WKUP = 19;
  IVT_INT_FLASH = 20;
  IVT_INT_RCC = 21;
  IVT_INT_EXTI0 = 22;
  IVT_INT_EXTI1 = 23;
  IVT_INT_EXTI2 = 24;
  IVT_INT_EXTI3 = 25;
  IVT_INT_EXTI4 = 26;
  IVT_INT_DMA1_Stream0 = 27;
  IVT_INT_DMA_STR0 = 27;
  IVT_INT_DMA1_Stream1 = 28;
  IVT_INT_DMA_STR1 = 28;
  IVT_INT_DMA1_Stream2 = 29;
  IVT_INT_DMA_STR2 = 29;
  IVT_INT_DMA1_Stream3 = 30;
  IVT_INT_DMA_STR3 = 30;
  IVT_INT_DMA1_Stream4 = 31;
  IVT_INT_DMA_STR4 = 31;
  IVT_INT_DMA1_Stream5 = 32;
  IVT_INT_DMA_STR5 = 32;
  IVT_INT_DMA1_Stream6 = 33;
  IVT_INT_DMA_STR6 = 33;
  IVT_INT_ADC = 34;
  IVT_INT_ADC1_2 = 34;
  IVT_INT_FDCAN1_IT0 = 35;
  IVT_INT_FDCAN2_IT0 = 36;
  IVT_INT_FDCAN1_IT1 = 37;
  IVT_INT_FDCAN2_IT1 = 38;
  IVT_INT_EXTI9_5 = 39;
  IVT_INT_TIM1_BRK = 40;
  IVT_INT_TIM1_UP = 41;
  IVT_INT_TIM1_TRG_COM = 42;
  IVT_INT_TIM1_CC = 43;
  IVT_INT_TIM_CC = 43;
  IVT_INT_TIM2 = 44;
  IVT_INT_TIM3 = 45;
  IVT_INT_TIM4 = 46;
  IVT_INT_I2C1_EV = 47;
  IVT_INT_I2C1_ER = 48;
  IVT_INT_I2C2_EV = 49;
  IVT_INT_I2C2_ER = 50;
  IVT_INT_SPI1 = 51;
  IVT_INT_SPI2 = 52;
  IVT_INT_USART1 = 53;
  IVT_INT_USART2 = 54;
  IVT_INT_USART3 = 55;
  IVT_INT_EXTI15_10 = 56;
  IVT_INT_RTC_Alarm = 57;
  IVT_INT_TIM8_BRK_TIM12 = 59;
  IVT_INT_TIM8_UP_TIM13 = 60;
  IVT_INT_TIM8_TRG_COM_TIM14 = 61;
  IVT_INT_TIM8_CC = 62;
  IVT_INT_DMA1_Stream7 = 63;
  IVT_INT_DMA1_STR7 = 63;
  IVT_INT_FMC = 64;
  IVT_INT_SDMMC1 = 65;
  IVT_INT_TIM5 = 66;
  IVT_INT_SPI3 = 67;
  IVT_INT_UART4 = 68;
  IVT_INT_UART5 = 69;
  IVT_INT_TIM6_DAC = 70;
  IVT_INT_TIM7 = 71;
  IVT_INT_DMA2_Stream0 = 72;
  IVT_INT_DMA2_STR0 = 72;
  IVT_INT_DMA2_Stream1 = 73;
  IVT_INT_DMA2_STR1 = 73;
  IVT_INT_DMA2_Stream2 = 74;
  IVT_INT_DMA2_STR2 = 74;
  IVT_INT_DMA2_Stream3 = 75;
  IVT_INT_DMA2_STR3 = 75;
  IVT_INT_DMA2_Stream4 = 76;
  IVT_INT_DMA2_STR4 = 76;
  IVT_INT_ETH = 77;
  IVT_INT_ETH_WKUP = 78;
  IVT_INT_FDCAN_CAL = 79;
  IVT_INT_DMA2_Stream5 = 84;
  IVT_INT_DMA2_STR5 = 84;
  IVT_INT_DMA2_Stream6 = 85;
  IVT_INT_DMA2_STR6 = 85;
  IVT_INT_DMA2_Stream7 = 86;
  IVT_INT_DMA2_STR7 = 86;
  IVT_INT_USART6 = 87;
  IVT_INT_I2C3_EV = 88;
  IVT_INT_I2C3_ER = 89;
  IVT_INT_OTG_HS_EP1_OUT = 90;
  IVT_INT_OTG_HP_EP1_OUT = 90;
  IVT_INT_OTG_HS_EP1_IN = 91;
  IVT_INT_OTG_HS_WKUP = 92;
  IVT_INT_OTG_HS = 93;
  IVT_INT_OTH_HS = 93;
  IVT_INT_DCMI = 94;
  IVT_INT_RNG = 96;
  IVT_INT_HASH_RNG = 96;
  IVT_INT_FPU = 97;
  IVT_INT_UART7 = 98;
  IVT_INT_UART8 = 99;
  IVT_INT_SPI4 = 100;
  IVT_INT_SPI5 = 101;
  IVT_INT_SPI6 = 102;
  IVT_INT_SAI1 = 103;
  IVT_INT_LTDC = 104;
  IVT_INT_LTDC_ER = 105;
  IVT_INT_DMA2D = 106;
  IVT_INT_SAI2 = 107;
  IVT_INT_QUADSPI = 108;
  IVT_INT_LPTIM1 = 109;
  IVT_INT_CEC = 110;
  IVT_INT_I2C4_EV = 111;
  IVT_INT_I2C4_ER = 112;
  IVT_INT_SPDIF_RX = 113;
  IVT_INT_SPDIF = 113;
  IVT_INT_OTG_FS_EP1_OUT = 114;
  IVT_INT_OTG_FS_EP1_IN = 115;
  IVT_INT_OTG_FS_WKUP = 116;
  IVT_INT_OTG_FS = 117;
  IVT_INT_DMAMUX1_OVR = 118;
  IVT_INT_DMAMUX1_OV = 118;
  IVT_INT_HRTIM1_Master = 119;
  IVT_INT_HRTIM1_MST = 119;
  IVT_INT_HRTIM1_TIMA = 120;
  IVT_INT_HRTIM1_TIMB = 121;
  IVT_INT_HRTIM_TIMB = 121;
  IVT_INT_HRTIM1_TIMC = 122;
  IVT_INT_HRTIM1_TIMD = 123;
  IVT_INT_HRTIM1_TIME = 124;
  IVT_INT_HRTIM_TIME = 124;
  IVT_INT_HRTIM1_FLT = 125;
  IVT_INT_DFSDM1_FLT0 = 126;
  IVT_INT_DFSDM1_FLT1 = 127;
  IVT_INT_DFSDM1_FLT2 = 128;
  IVT_INT_DFSDM1_FLT3 = 129;
  IVT_INT_SAI3 = 130;
  IVT_INT_SWPMI1 = 131;
  IVT_INT_TIM15 = 132;
  IVT_INT_TIM16 = 133;
  IVT_INT_TIM17 = 134;
  IVT_INT_MDIOS_WKUP = 135;
  IVT_INT_MDIOS = 136;
  IVT_INT_JPEG = 137;
  IVT_INT_MDMA = 138;
  IVT_INT_SDMMC2 = 140;
  IVT_INT_HSEM1 = 141;
  IVT_INT_ADC3 = 143;
  IVT_INT_DMAMUX2_OVR = 144;
  IVT_INT_BDMA_Channel0 = 145;
  IVT_INT_BDMA_CH0 = 145;
  IVT_INT_BDMA_Channel1 = 146;
  IVT_INT_BDMA_CH1 = 146;
  IVT_INT_BDMA_Channel2 = 147;
  IVT_INT_BDMA_CH2 = 147;
  IVT_INT_BDMA_Channel3 = 148;
  IVT_INT_BDMA_CH3 = 148;
  IVT_INT_BDMA_Channel4 = 149;
  IVT_INT_BDMA_CH4 = 149;
  IVT_INT_BDMA_Channel5 = 150;
  IVT_INT_BDMA_CH5 = 150;
  IVT_INT_BDMA_Channel6 = 151;
  IVT_INT_BDMA_CH6 = 151;
  IVT_INT_BDMA_Channel7 = 152;
  IVT_INT_BDMA_CH7 = 152;
  IVT_INT_COMP = 153;
  IVT_INT_LPTIM2 = 154;
  IVT_INT_LPTIM3 = 155;
  IVT_INT_LPTIM4 = 156;
  IVT_INT_LPTIM5 = 157;
  IVT_INT_LPUART1 = 158;
  IVT_INT_LPUART = 158;
  IVT_INT_CRS = 160;
  IVT_INT_ECC = 161;
  IVT_INT_SAI4 = 162;
  IVT_INT_WAKEUP_PIN = 165;
  IVT_INT_WKUP = 165;
procedure NVIC_IntEnable(const IVT: LongWord);
procedure NVIC_IntDisable(const IVT: LongWord);
procedure NVIC_SetIntPriority(const IVT, Priority: LongWord);
implementation

{ ISER and ICER accept a word mask. }
procedure StoreRegister(Address, Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

{ Each implemented external IRQ owns its priority byte. }
procedure StorePriority(Address, Value: LongWord); assembler; nostackframe;
asm
  strb r1, [r0]
end;

procedure CompleteDisable; assembler; nostackframe;
asm
  dsb
  isb
end;

function ExternalNumber(IVT: LongWord): LongWord;
begin
  case IVT of
    16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27,
    28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39,
    40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51,
    52, 53, 54, 55, 56, 57, 59, 60, 61, 62, 63, 64,
    65, 66, 67, 68, 69, 70, 71, 72, 73, 74, 75, 76,
    77, 78, 79, 84, 85, 86, 87, 88, 89, 90, 91, 92,
    93, 94, 96, 97, 98, 99, 100, 101, 102, 103, 104, 105,
    106, 107, 108, 109, 110, 111, 112, 113, 114, 115, 116, 117,
    118, 119, 120, 121, 122, 123, 124, 125, 126, 127, 128, 129,
    130, 131, 132, 133, 134, 135, 136, 137, 138, 140, 141, 143,
    144, 145, 146, 147, 148, 149, 150, 151, 152, 153, 154, 155,
    156, 157, 158, 160, 161, 162, 165:
      Result := IVT - 16;
  else
    Halt(206);
  end;
end;

procedure NVIC_IntEnable(const IVT: LongWord);
var IRQ: LongWord;
begin
  IRQ := ExternalNumber(IVT);
  StoreRegister($E000E100 + (IRQ shr 5) * 4, LongWord(1) shl (IRQ and 31));
end;

procedure NVIC_IntDisable(const IVT: LongWord);
var IRQ: LongWord;
begin
  IRQ := ExternalNumber(IVT);
  StoreRegister($E000E180 + (IRQ shr 5) * 4, LongWord(1) shl (IRQ and 31));
  CompleteDisable;
end;

procedure NVIC_SetIntPriority(const IVT, Priority: LongWord);
begin
  if Priority > 15 then Halt(206);
  StorePriority($E000E400 + ExternalNumber(IVT), Priority shl 4);
end;

end.
