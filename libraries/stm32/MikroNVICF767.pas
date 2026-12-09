unit MikroNVICF767;
{$mode objfpc}{$H-}{$R-}{$Q-}
{$ifndef FPC_MCU_STM32F767ZI}
{$fatal MikroNVICF767 requires STM32F767ZI}
{$endif}
interface
const
  { External vector indices from the verified F767 device table. }
  IVT_INT_WWDG = 16;
  IVT_INT_PVD = 17;
  IVT_INT_TAMP_STAMP = 18;
  IVT_INT_RTC_WKUP = 19;
  IVT_INT_FLASH = 20;
  IVT_INT_RCC = 21;
  IVT_INT_EXTI0 = 22;
  IVT_INT_EXTI1 = 23;
  IVT_INT_EXTI2 = 24;
  IVT_INT_EXTI3 = 25;
  IVT_INT_EXTI4 = 26;
  IVT_INT_DMA1_Stream0 = 27;
  IVT_INT_DMA1_Stream1 = 28;
  IVT_INT_DMA1_Stream2 = 29;
  IVT_INT_DMA1_Stream3 = 30;
  IVT_INT_DMA1_Stream4 = 31;
  IVT_INT_DMA1_Stream5 = 32;
  IVT_INT_DMA1_Stream6 = 33;
  IVT_INT_ADC = 34;
  IVT_INT_CAN1_TX = 35;
  IVT_INT_CAN1_RX0 = 36;
  IVT_INT_CAN1_RX1 = 37;
  IVT_INT_CAN1_SCE = 38;
  IVT_INT_EXTI9_5 = 39;
  IVT_INT_TIM1_BRK_TIM9 = 40;
  IVT_INT_TIM1_UP_TIM10 = 41;
  IVT_INT_TIM1_TRG_COM_TIM11 = 42;
  IVT_INT_TIM1_CC = 43;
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
  IVT_INT_OTG_FS_WKUP = 58;
  IVT_INT_TIM8_BRK_TIM12 = 59;
  IVT_INT_TIM8_UP_TIM13 = 60;
  IVT_INT_TIM8_TRG_COM_TIM14 = 61;
  IVT_INT_TIM8_CC = 62;
  IVT_INT_DMA1_Stream7 = 63;
  IVT_INT_FMC = 64;
  IVT_INT_SDMMC1 = 65;
  IVT_INT_TIM5 = 66;
  IVT_INT_SPI3 = 67;
  IVT_INT_UART4 = 68;
  IVT_INT_UART5 = 69;
  IVT_INT_TIM6_DAC = 70;
  IVT_INT_TIM7 = 71;
  IVT_INT_DMA2_Stream0 = 72;
  IVT_INT_DMA2_Stream1 = 73;
  IVT_INT_DMA2_Stream2 = 74;
  IVT_INT_DMA2_Stream3 = 75;
  IVT_INT_DMA2_Stream4 = 76;
  IVT_INT_ETH = 77;
  IVT_INT_ETH_WKUP = 78;
  IVT_INT_CAN2_TX = 79;
  IVT_INT_CAN2_RX0 = 80;
  IVT_INT_CAN2_RX1 = 81;
  IVT_INT_CAN2_SCE = 82;
  IVT_INT_OTG_FS = 83;
  IVT_INT_DMA2_Stream5 = 84;
  IVT_INT_DMA2_Stream6 = 85;
  IVT_INT_DMA2_Stream7 = 86;
  IVT_INT_USART6 = 87;
  IVT_INT_I2C3_EV = 88;
  IVT_INT_I2C3_ER = 89;
  IVT_INT_OTG_HS_EP1_OUT = 90;
  IVT_INT_OTG_HS_EP1_IN = 91;
  IVT_INT_OTG_HS_WKUP = 92;
  IVT_INT_OTG_HS = 93;
  IVT_INT_DCMI = 94;
  IVT_INT_OTG_RNG = 96;
  IVT_INT_FPU = 97;
  IVT_INT_UART7 = 98;
  IVT_INT_UART8 = 99;
  IVT_INT_SPI4 = 100;
  IVT_INT_SPI5 = 101;
  IVT_INT_SPI6 = 102;
  IVT_INT_SAI1 = 103;
  IVT_INT_LCD_TFT = 104;
  IVT_INT_LCD_TFT_ERROR = 105;
  IVT_INT_DMA2D = 106;
  IVT_INT_SAI2 = 107;
  IVT_INT_QUAD_SPI = 108;
  IVT_INT_LP_TMR1 = 109;
  IVT_INT_HDMI_CEC = 110;
  IVT_INT_I2C4_EV = 111;
  IVT_INT_I2C4_ER = 112;
  IVT_INT_SPDIFRX = 113;
  IVT_INT_DFSDM1_FLT0 = 115;
  IVT_INT_DFSDM1_FLT1 = 116;
  IVT_INT_DFSDM1_FLT2 = 117;
  IVT_INT_DFSDM1_FLT3 = 118;
  IVT_INT_SDMMC2 = 119;
  IVT_INT_CAN3_TX = 120;
  IVT_INT_CAN3_RX0 = 121;
  IVT_INT_CAN3_RX1 = 122;
  IVT_INT_CAN3_SCE = 123;
  IVT_INT_JPEG = 124;
  IVT_INT_MDIOS = 125;
  _NVIC_INT_PRIORITY_LVL7 = 7;

procedure NVIC_IntEnable(const IVT: LongWord);
procedure NVIC_IntDisable(const IVT: LongWord);
procedure NVIC_SetIntPriority(const IVT, Priority: LongWord);
implementation

{ Explicit word stores: ISER/ICER are write-one registers, not RAM. }
procedure StoreRegister(Address, Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

function LoadRegister(Address: LongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

procedure CompleteDisable; assembler; nostackframe;
asm
  dsb
  isb
end;

function ExternalNumber(IVT: LongWord): LongWord;
begin
  case IVT of
    16..94, 96..113, 115..125: Result := IVT - 16;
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
var IRQ, Address, Shift, Previous: LongWord;
begin
  if Priority > 15 then Halt(206);
  IRQ := ExternalNumber(IVT);
  Address := $E000E400 + (IRQ and not LongWord(3));
  Shift := (IRQ and 3) * 8 + 4;
  Previous := LoadRegister(Address);
  StoreRegister(Address, (Previous and not (LongWord(15) shl Shift)) or (Priority shl Shift));
end;

end.
