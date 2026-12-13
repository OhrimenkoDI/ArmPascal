{ STM32H7 HAL GPIO subset. Copyright (c) STMicroelectronics. BSD-3-Clause. }
unit stm32h7xx_hal_gpio;
{$mode objfpc}{$H-}

interface

uses stm32h743xx;

type
  GPIO_InitTypeDef = record
    Pin, Mode, Pull, Speed, Alternate: LongWord;
  end;
  PGPIO_InitTypeDef = ^GPIO_InitTypeDef;
  GPIO_PinState = (GPIO_PIN_RESET, GPIO_PIN_SET);

const
  GPIO_PIN_3 = 1 shl 3;
  GPIO_PIN_All = $FFFF;
  GPIO_MODE_INPUT = 0;
  GPIO_MODE_OUTPUT_PP = 1;
  GPIO_MODE_OUTPUT_OD = $11;
  GPIO_MODE_AF_PP = 2;
  GPIO_MODE_ANALOG = 3;
  GPIO_NOPULL = 0;
  GPIO_PULLUP = 1;
  GPIO_PULLDOWN = 2;
  GPIO_SPEED_FREQ_LOW = 0;
  GPIO_SPEED_FREQ_MEDIUM = 1;
  GPIO_SPEED_FREQ_HIGH = 2;
  GPIO_SPEED_FREQ_VERY_HIGH = 3;
  GPIO_AF1_TIM1 = 1;
  GPIO_AF5_SPI4 = 5;
  GPIO_AF9_QUADSPI = 9;
  GPIO_AF10_QUADSPI = 10;

procedure HAL_GPIO_Init(GPIOx: PGPIO_TypeDef; GPIO_Init: PGPIO_InitTypeDef);
procedure HAL_GPIO_DeInit(GPIOx: PGPIO_TypeDef; GPIO_Pin: Word);
function HAL_GPIO_ReadPin(GPIOx: PGPIO_TypeDef; GPIO_Pin: Word): GPIO_PinState;
procedure HAL_GPIO_WritePin(GPIOx: PGPIO_TypeDef; GPIO_Pin: Word; PinState: GPIO_PinState);
procedure HAL_GPIO_TogglePin(GPIOx: PGPIO_TypeDef; GPIO_Pin: Word);

implementation

procedure HAL_GPIO_Init(GPIOx: PGPIO_TypeDef; GPIO_Init: PGPIO_InitTypeDef);
var
  position, bitMask, shift, afShift: LongWord;
begin
  if (GPIO_Init = nil) or ((GPIO_Init^.Mode <> GPIO_MODE_OUTPUT_PP) and
    (GPIO_Init^.Mode <> GPIO_MODE_OUTPUT_OD) and (GPIO_Init^.Mode <> GPIO_MODE_ANALOG) and
    (GPIO_Init^.Mode <> GPIO_MODE_INPUT) and (GPIO_Init^.Mode <> GPIO_MODE_AF_PP)) then
    Exit;
  for position := 0 to 15 do
  begin
    bitMask := LongWord(1) shl position;
    if (GPIO_Init^.Pin and bitMask) = 0 then
      Continue;
    shift := position * 2;
    if (GPIO_Init^.Mode and 3) in [1, 2] then
    begin
      MODIFY_REG(PtrUInt(@GPIOx^.OSPEEDR), 3 shl shift, (GPIO_Init^.Speed and 3) shl shift);
      MODIFY_REG(PtrUInt(@GPIOx^.OTYPER), bitMask, ((GPIO_Init^.Mode shr 4) and 1) shl position);
    end;
    if GPIO_Init^.Mode <> GPIO_MODE_ANALOG then
      MODIFY_REG(PtrUInt(@GPIOx^.PUPDR), 3 shl shift, (GPIO_Init^.Pull and 3) shl shift);
    if GPIO_Init^.Mode = GPIO_MODE_AF_PP then
    begin
      afShift := (position and 7) * 4;
      MODIFY_REG(PtrUInt(@GPIOx^.AFR[position shr 3]), 15 shl afShift,
        (GPIO_Init^.Alternate and 15) shl afShift);
    end;
    MODIFY_REG(PtrUInt(@GPIOx^.MODER), 3 shl shift, (GPIO_Init^.Mode and 3) shl shift);
  end;
end;

procedure HAL_GPIO_DeInit(GPIOx: PGPIO_TypeDef; GPIO_Pin: Word);
var
  position, bitMask, shift, afShift: LongWord;
begin
  for position := 0 to 15 do
  begin
    bitMask := LongWord(1) shl position;
    if (GPIO_Pin and bitMask) = 0 then
      Continue;
    shift := position * 2;
    afShift := (position and 7) * 4;
    MODIFY_REG(PtrUInt(@GPIOx^.MODER), 0, 3 shl shift);
    MODIFY_REG(PtrUInt(@GPIOx^.AFR[position shr 3]), 15 shl afShift, 0);
    MODIFY_REG(PtrUInt(@GPIOx^.OSPEEDR), 3 shl shift, 0);
    MODIFY_REG(PtrUInt(@GPIOx^.OTYPER), bitMask, 0);
    MODIFY_REG(PtrUInt(@GPIOx^.PUPDR), 3 shl shift, 0);
  end;
end;

function HAL_GPIO_ReadPin(GPIOx: PGPIO_TypeDef; GPIO_Pin: Word): GPIO_PinState;
begin
  if (READ_REG(PtrUInt(@GPIOx^.IDR)) and GPIO_Pin) <> 0 then
    Result := GPIO_PIN_SET
  else
    Result := GPIO_PIN_RESET;
end;

procedure HAL_GPIO_WritePin(GPIOx: PGPIO_TypeDef; GPIO_Pin: Word; PinState: GPIO_PinState);
begin
  if PinState = GPIO_PIN_RESET then
    WRITE_REG(PtrUInt(@GPIOx^.BSRR), LongWord(GPIO_Pin) shl 16)
  else
    WRITE_REG(PtrUInt(@GPIOx^.BSRR), GPIO_Pin);
end;

procedure HAL_GPIO_TogglePin(GPIOx: PGPIO_TypeDef; GPIO_Pin: Word);
var
  odr: LongWord;
begin
  odr := READ_REG(PtrUInt(@GPIOx^.ODR));
  WRITE_REG(PtrUInt(@GPIOx^.BSRR), ((odr and GPIO_Pin) shl 16) or
    (not odr and GPIO_Pin));
end;

end.
