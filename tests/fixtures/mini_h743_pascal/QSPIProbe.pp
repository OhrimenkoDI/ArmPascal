program QSPIProbe;
{$mode objfpc}{$H-}

uses stm32h7xx_hal, stm32h7xx_hal_qspi, quadspi;

var
  cmd: QSPI_CommandTypeDef;
  polling: QSPI_AutoPollingTypeDef;
  mapped: QSPI_MemoryMappedTypeDef;
  buffer: array[0..1] of Byte;
  Results: array[0..12] of LongWord; public name 'QSPIProbeResult';

begin
  HAL_Init;
  Results[0] := MX_QUADSPI_Init;
  cmd.Instruction := $06;
  cmd.InstructionMode := QSPI_INSTRUCTION_1_LINE;
  Results[1] := HAL_QSPI_Command(@hqspi, @cmd, 5);
  cmd.Instruction := $03;
  cmd.Address := $123456;
  cmd.AddressSize := QSPI_ADDRESS_24_BITS;
  cmd.AddressMode := QSPI_ADDRESS_1_LINE;
  cmd.DataMode := QSPI_DATA_1_LINE;
  cmd.NbData := 2;
  Results[2] := HAL_QSPI_Command(@hqspi, @cmd, 5);
  Results[3] := HAL_QSPI_Receive(@hqspi, @buffer[0], 5);
  Results[4] := buffer[0] or (LongWord(buffer[1]) shl 8);
  cmd.Instruction := $31;
  cmd.AddressMode := QSPI_ADDRESS_NONE;
  cmd.NbData := 1;
  buffer[0] := 2;
  Results[5] := HAL_QSPI_Command(@hqspi, @cmd, 5);
  Results[6] := HAL_QSPI_Transmit(@hqspi, @buffer[0], 5);
  cmd.Instruction := $05;
  polling.Match := 0;
  polling.Mask := 1;
  polling.Interval := 16;
  polling.StatusBytesSize := 1;
  polling.AutomaticStop := QSPI_AUTOMATIC_STOP_ENABLE;
  Results[7] := HAL_QSPI_AutoPolling(@hqspi, @cmd, @polling, 5);
  cmd.Instruction := $EB;
  cmd.InstructionMode := QSPI_INSTRUCTION_4_LINES;
  cmd.AddressMode := QSPI_ADDRESS_4_LINES;
  cmd.AlternateByteMode := QSPI_ALTERNATE_BYTES_4_LINES;
  cmd.AlternateBytes := $FF;
  cmd.DataMode := QSPI_DATA_4_LINES;
  cmd.DummyCycles := 8;
  Results[8] := HAL_QSPI_MemoryMapped(@hqspi, @cmd, @mapped);
  Results[9] := HAL_QSPI_Command(@hqspi, @cmd, 5);
  Results[10] := HAL_QSPI_Abort(@hqspi);
  cmd.Instruction := $99;
  cmd.DataMode := QSPI_DATA_NONE;
  Results[11] := HAL_QSPI_Command(@hqspi, @cmd, 5);
  if HAL_QSPI_DeInit(@hqspi) <> 0 then
    Exit;
  Results[12] := $600D0743;
end.
