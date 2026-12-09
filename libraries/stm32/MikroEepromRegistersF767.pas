unit MikroEepromRegistersF767;
{$mode objfpc}
{$ifndef FPC_MCU_STM32F767ZI}
{$fatal F767 EEPROM DMA target mismatch}
{$endif}
interface
var
  APCEEPROM_RCC_AHB1ENR: System.LongWord absolute $40023830;
  APCEEPROM_I2C2_CR1: System.LongWord absolute $40005800;
  APCEEPROM_I2C2_CR2: System.LongWord absolute $40005804;
  APCEEPROM_DMA1_LIFCR: System.LongWord absolute $40026008;
  APCEEPROM_DMA1_HIFCR: System.LongWord absolute $4002600C;
  APCEEPROM_DMA1_S3CR: System.LongWord absolute $40026058;
  APCEEPROM_DMA1_S3NDTR: System.LongWord absolute $4002605C;
  APCEEPROM_DMA1_S3PAR: System.LongWord absolute $40026060;
  APCEEPROM_DMA1_S3M0AR: System.LongWord absolute $40026064;
  APCEEPROM_DMA1_S3FCR: System.LongWord absolute $4002606C;
  APCEEPROM_DMA1_S4CR: System.LongWord absolute $40026070;
  APCEEPROM_DMA1_S4NDTR: System.LongWord absolute $40026074;
  APCEEPROM_DMA1_S4PAR: System.LongWord absolute $40026078;
  APCEEPROM_DMA1_S4M0AR: System.LongWord absolute $4002607C;
  APCEEPROM_DMA1_S4FCR: System.LongWord absolute $40026084;
implementation
end.
