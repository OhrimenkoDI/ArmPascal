unit MikroNVICF401;
{$mode objfpc}{$H-}{$R-}{$Q-}
interface
{$ifndef FPC_MCU_STM32F401CC}
{$ifndef FPC_MCU_STM32F401RC}
{$ifndef FPC_MCU_STM32F401RE}
{$fatal MikroNVICF401 requires a verified STM32F401CC/RC/RE target}
{$endif}{$endif}{$endif}
const
  IVT_INT_WWDG = 16;
  IVT_INT_EXTI16_PVD = 17;
  IVT_INT_EXTI21_TAMP_STAMP = 18;
  IVT_INT_EXTI22_RTC_WKUP = 19;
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
  IVT_INT_EXTI15_10 = 56;
  IVT_INT_EXTI17_RTC_ALARM = 57;
  IVT_INT_EXTI18_OTG_FS_WKUP = 58;
  IVT_INT_DMA1_Stream7 = 63;
  IVT_INT_SDIO = 65;
  IVT_INT_TIM5 = 66;
  IVT_INT_SPI3 = 67;
  IVT_INT_DMA2_Stream0 = 72;
  IVT_INT_DMA2_Stream1 = 73;
  IVT_INT_DMA2_Stream2 = 74;
  IVT_INT_DMA2_Stream3 = 75;
  IVT_INT_DMA2_Stream4 = 76;
  IVT_INT_OTG_FS = 83;
  IVT_INT_DMA2_Stream5 = 84;
  IVT_INT_DMA2_Stream6 = 85;
  IVT_INT_DMA2_Stream7 = 86;
  IVT_INT_USART6 = 87;
  IVT_INT_I2C3_EV = 88;
  IVT_INT_I2C3_ER = 89;
  IVT_INT_FPU = 97;
  IVT_INT_SPI4 = 100;
procedure NVIC_IntEnable(const IVT: LongWord);
procedure NVIC_IntDisable(const IVT: LongWord);
implementation

{ Explicit word stores: ISER/ICER are write-one registers, not RAM. }
procedure StoreRegister(Address, Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

procedure CompleteDisable; assembler; nostackframe;
asm
  dsb
  isb
end;

function ExternalNumber(IVT: LongWord): LongWord;
begin
  case IVT of
    16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31,32,33,34,39,40,41,42,43,44,45,46,47,48,49,50,51,52,53,54,56,57,58,63,65,66,67,72,73,74,75,76,83,84,85,86,87,88,89,97,100: Result := IVT - 16;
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
end.
