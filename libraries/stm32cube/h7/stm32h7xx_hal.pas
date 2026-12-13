{ STM32H7 HAL time base subset. Copyright (c) STMicroelectronics. BSD-3-Clause. }
unit stm32h7xx_hal;
{$mode objfpc}{$H-}

interface

uses stm32h7xx_hal_def;

type
  HAL_MspInitProc = procedure;

const
  TICK_INT_PRIORITY = 0;

var
  HAL_MspInitHook: HAL_MspInitProc;
  uwTickPrio: LongWord;

function HAL_Init: HAL_StatusTypeDef;
function HAL_InitTick(TickPriority: LongWord): HAL_StatusTypeDef;
procedure HAL_IncTick;
function HAL_GetTick: LongWord;
procedure HAL_Delay(Delay: LongWord);

implementation

uses stm32h743xx, core_cm7, system_stm32h7xx;

var
  uwTick: LongWord;

function HAL_InitTick(TickPriority: LongWord): HAL_StatusTypeDef;
begin
  if (TickPriority > 15) or (SysTick_Config(SystemCoreClock div 1000) <> 0) then
    Exit(HAL_ERROR);
  MODIFY_REG($E000ED20, $FF000000, TickPriority shl 28);
  uwTickPrio := TickPriority;
  Result := HAL_OK;
end;

function HAL_Init: HAL_StatusTypeDef;
begin
  { AIRCR write key and NVIC_PRIORITYGROUP_4 (four pre-emption bits). }
  WRITE_REG($E000ED0C, (READ_REG($E000ED0C) and $0000F8FF) or $05FA0300);
  Result := HAL_InitTick(TICK_INT_PRIORITY);
  if (Result = HAL_OK) and Assigned(HAL_MspInitHook) then
    HAL_MspInitHook;
end;

procedure HAL_IncTick;
begin
  WRITE_REG(PtrUInt(@uwTick), READ_REG(PtrUInt(@uwTick)) + 1);
end;

function HAL_GetTick: LongWord;
begin
  Result := READ_REG(PtrUInt(@uwTick));
end;

procedure HAL_Delay(Delay: LongWord);
var
  tickstart, wait: LongWord;
begin
  tickstart := HAL_GetTick;
  wait := Delay;
  if wait < HAL_MAX_DELAY then
    Inc(wait);
  while LongWord(HAL_GetTick - tickstart) < wait do
    ;
end;

end.
