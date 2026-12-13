program LCDTransportProbe;
{$mode objfpc}{$H-}

uses spi, tim, stm32h7xx_hal, stm32h7xx_hal_spi,
  stm32h7xx_hal_tim, stm32h7xx_hal_tim_ex, stm32h7xx_hal_gpio;

var
  ProbeResult: array[0..19] of LongWord; public name 'LCDTransportProbeResult';
  txData: array[0..3] of Byte;
  rxData: array[0..4] of Byte;

begin
  ProbeResult[0] := MX_SPI4_Init;
  ProbeResult[1] := MX_TIM1_Init;
  ProbeResult[2] := HAL_TIMEx_PWMN_Start(@htim1, TIM_CHANNEL_2);
  ProbeResult[3] := __HAL_TIM_SetCompare(@htim1, TIM_CHANNEL_2, 735);
  ProbeResult[4] := __HAL_TIM_GetCompare(@htim1, TIM_CHANNEL_2);
  ProbeResult[5] := HAL_TIMEx_PWMN_Start(@htim1, TIM_CHANNEL_2);
  ProbeResult[6] := __HAL_TIM_SetCompare(@htim1, 0, 1000);
  txData[0] := $A5;
  txData[1] := 0;
  txData[2] := $FF;
  txData[3] := $39;
  ProbeResult[7] := HAL_SPI_Transmit(@hspi4, @txData[0], Length(txData), 100);
  rxData[0] := $ED;
  rxData[4] := $BA;
  ProbeResult[8] := HAL_SPI_Receive(@hspi4, @rxData[1], 3, 100);
  ProbeResult[9] := LongWord(rxData[0]) or (LongWord(rxData[1]) shl 8) or
    (LongWord(rxData[2]) shl 16) or (LongWord(rxData[3]) shl 24);
  ProbeResult[10] := rxData[4];
  ProbeResult[11] := HAL_SPI_Transmit(@hspi4, @txData[0], 1, 3);
  ProbeResult[12] := hspi4.ErrorCode;
  ProbeResult[13] := HAL_SPI_Transmit(@hspi4, @txData[3], 1, 100);
  ProbeResult[14] := HAL_SPI_Transmit(@hspi4, @txData[3], 1, $FFFFFFFF);
  ProbeResult[15] := hspi4.ErrorCode;
  ProbeResult[16] := HAL_SPI_DeInit(@hspi4);
  ProbeResult[17] := MX_SPI4_Init(GPIO_SPEED_FREQ_MEDIUM);
  hspi4.Init.DataSize := 15;
  ProbeResult[18] := HAL_SPI_Init(@hspi4);
  ProbeResult[19] := hspi4.ErrorCode;
end.
