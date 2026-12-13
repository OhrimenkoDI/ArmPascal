{ STM32H7 HAL PWR subset. Copyright (c) STMicroelectronics. BSD-3-Clause. }
unit stm32h7xx_hal_pwr;
{$mode objfpc}{$H-}

interface

const
  PWR_REGULATOR_VOLTAGE_SCALE3 = $4000;
  PWR_REGULATOR_VOLTAGE_SCALE2 = $8000;
  PWR_FLAG_VOSRDY = $10;
  PWR_FLAG_SB = $04;
  PWR_WAKEUP_PIN4 = $08;

procedure __HAL_PWR_VOLTAGESCALING_CONFIG(Regulator: LongWord);
function __HAL_PWR_GET_FLAG(Flag: LongWord): Boolean;
procedure __HAL_PWR_CLEAR_FLAG(Flag: LongWord);
procedure HAL_PWR_EnableBkUpAccess;
procedure HAL_PWR_DisableWakeUpPin(WakeUpPinx: LongWord);
procedure HAL_PWR_EnterSTANDBYMode;

implementation

uses stm32h743xx, core_cm7;

procedure __HAL_PWR_VOLTAGESCALING_CONFIG(Regulator: LongWord);
begin
  { STM32H743 non-overdrive settings use D3CR; SCALE0 uses a separate path. }
  if (Regulator <> PWR_REGULATOR_VOLTAGE_SCALE3) and
     (Regulator <> PWR_REGULATOR_VOLTAGE_SCALE2) and (Regulator <> $C000) then
    Exit;
  MODIFY_REG($5800042C, 1, 0);
  READ_REG($5800042C);
  MODIFY_REG(PWR_D3CR, $C000, Regulator);
  READ_REG(PWR_D3CR);
end;

function __HAL_PWR_GET_FLAG(Flag: LongWord): Boolean;
begin
  case Flag of
    PWR_FLAG_VOSRDY: Result := (READ_REG(PWR_D3CR) and $2000) <> 0;
    PWR_FLAG_SB: Result := (READ_REG(PWR_CPUCR) and $40) <> 0;
  else
    Result := False;
  end;
end;

procedure __HAL_PWR_CLEAR_FLAG(Flag: LongWord);
begin
  if Flag = PWR_FLAG_SB then
    MODIFY_REG(PWR_CPUCR, 0, 1 shl 9);
end;

procedure HAL_PWR_DisableWakeUpPin(WakeUpPinx: LongWord);
begin
  MODIFY_REG(PWR_WKUPEPR, WakeUpPinx and $3F, 0);
end;

procedure HAL_PWR_EnableBkUpAccess;
begin
  MODIFY_REG(PWR_CR1, 0, 1 shl 8);
  READ_REG(PWR_CR1);
end;

procedure HAL_PWR_EnterSTANDBYMode;
begin
  MODIFY_REG(PWR_CPUCR, 0, $07);
  MODIFY_REG($E000ED10, 0, 1 shl 2);
  __DSB;
  __ISB;
  __WFI;
end;

end.
