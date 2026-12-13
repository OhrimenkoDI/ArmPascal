program W25QSpiProbe;
{$mode objfpc}{$H-}

uses stm32h7xx_hal, w25qxx_spi1;

var
  Data: array[0..2] of Byte;
  Results: array[0..9] of LongWord; public name 'W25QSpiProbeResult';

begin
  HAL_Init;
  Results[0] := W25Q_SPI_Init;
  Results[1] := W25Q_SPI_Capacity;
  Results[2] := W25Q_SPI_EraseSector($1000);
  Data[0] := $12;
  Data[1] := $34;
  Data[2] := $56;
  Results[3] := W25Q_SPI_WriteNoCheck(@Data[0], $10FF, SizeOf(Data));
  Results[4] := W25Q_SPI_Read(@Data[0], $10FF, SizeOf(Data));
  Results[5] := LongWord(Data[0]) or (LongWord(Data[1]) shl 8) or (LongWord(Data[2]) shl 16);
  Results[6] := W25Q_SPI_EraseSector($1001);
  Results[7] := W25Q_SPI_Read(@Data[0], W25Q_SPI_Capacity-1, 2);
  Results[8] := W25Q_SPI_Read(@Data[0], W25Q_SPI_Capacity-1, 1);
  Results[9] := W25Q_SPI_Read(@Data[0], 0, 1);
end.
