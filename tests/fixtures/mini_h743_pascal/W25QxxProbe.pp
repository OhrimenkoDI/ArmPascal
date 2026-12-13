program W25QxxProbe;
{$mode objfpc}{$H-}

uses stm32h7xx_hal, w25qxx_qspi;

var
  Data: array[0..2] of Byte;
  Allow128: Boolean; public name 'W25QxxProbeAllow128';
  Results: array[0..12] of LongWord; public name 'W25QxxProbeResult';

begin
  HAL_Init;
  Results[0] := w25qxx_Init(Allow128);
  Results[1] := w25qxx_ID;
  Results[11] := w25qxx_Capacity;
  if Results[0] <> 0 then Halt;
  Results[2] := w25qxx_StatusReg[1];
  Results[3] := w25qxx_EnterQPI;
  Results[4] := W25qxx_EraseSector($1000);
  Data[0] := $AA;
  Data[1] := $5A;
  Data[2] := $55;
  Results[5] := W25qxx_WriteNoCheck(@Data[0], $10FF, SizeOf(Data));
  Results[6] := W25qxx_Read(@Data[0], $10FF, SizeOf(Data));
  Results[7] := LongWord(Data[0]) or (LongWord(Data[1]) shl 8) or (LongWord(Data[2]) shl 16);
  Results[8] := W25qxx_EraseSector(1);
  Results[9] := W25qxx_Read(@Data[0], w25qxx_Capacity - 1, SizeOf(Data));
  Results[12] := W25qxx_Read(@Data[0], w25qxx_Capacity - 1, 1);
  Results[10] := w25qxx_Startup(w25qxx_DTRMode);
end.
