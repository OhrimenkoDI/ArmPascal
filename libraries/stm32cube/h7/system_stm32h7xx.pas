{ STM32H7 CMSIS device system subset. Copyright (c) STMicroelectronics. BSD-3-Clause. }
unit system_stm32h7xx;
{$mode objfpc}{$H-}

interface

const
  HSI_VALUE = 64000000;
  D1CorePrescTable: array[0..15] of Byte = (0,0,0,0,0,0,0,0,1,2,3,4,6,7,8,9);

var
  SystemCoreClock: LongWord = HSI_VALUE;
  SystemD2Clock: LongWord = HSI_VALUE;

procedure SystemInit;

implementation

uses stm32h743xx;

procedure SystemInit;
begin
  { Reset startup sets VTOR and FPU before entering Pascal. Trim the AXI
    outstanding-read limit on revisions older than V, as in SystemInit. }
  if (READ_REG($5C001000) and $FFFF0000) < $20000000 then
    WRITE_REG($51008108, 1);
end;

end.
