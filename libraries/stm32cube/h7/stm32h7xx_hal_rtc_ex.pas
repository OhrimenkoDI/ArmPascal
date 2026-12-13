{ STM32H743 RTC backup subset. Copyright (c) STMicroelectronics. BSD-3-Clause. }
unit stm32h7xx_hal_rtc_ex;
{$mode objfpc}{$H-}

interface

uses stm32h7xx_hal_rtc;

const
  RTC_BKP_DR1 = 1;

function HAL_RTCEx_BKUPRead(hrtc: PRTC_HandleTypeDef; BackupRegister: LongWord): LongWord;
procedure HAL_RTCEx_BKUPWrite(hrtc: PRTC_HandleTypeDef; BackupRegister, Data: LongWord);

implementation

uses stm32h743xx;

const
  RTC_BKP0R = RTC + $50;

function HAL_RTCEx_BKUPRead(hrtc: PRTC_HandleTypeDef; BackupRegister: LongWord): LongWord;
begin
  if (hrtc = nil) or (hrtc^.Instance <> RTC) or (BackupRegister > 31) then
    Exit(0);
  Result := READ_REG(RTC_BKP0R + 4 * BackupRegister);
end;

procedure HAL_RTCEx_BKUPWrite(hrtc: PRTC_HandleTypeDef; BackupRegister, Data: LongWord);
begin
  if (hrtc = nil) or (hrtc^.Instance <> RTC) or (BackupRegister > 31) then
    Exit;
  WRITE_REG(RTC_BKP0R + 4 * BackupRegister, Data);
end;

end.
