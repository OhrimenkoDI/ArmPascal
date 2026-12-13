{ STM32H743 RTC calendar subset. Copyright (c) STMicroelectronics. BSD-3-Clause. }
unit stm32h7xx_hal_rtc;
{$mode objfpc}{$H-}

interface

uses stm32h7xx_hal_def;

type
  RTC_InitTypeDef = record
    HourFormat, AsynchPrediv, SynchPrediv, OutPut: LongWord;
    OutPutPolarity, OutPutType, OutPutRemap: LongWord;
  end;
  RTC_HandleTypeDef = record
    Instance: PtrUInt;
    Init: RTC_InitTypeDef;
  end;
  PRTC_HandleTypeDef = ^RTC_HandleTypeDef;
  RTC_TimeTypeDef = record
    Hours, Minutes, Seconds, TimeFormat: Byte;
    SubSeconds, SecondFraction, DayLightSaving, StoreOperation: LongWord;
  end;
  PRTC_TimeTypeDef = ^RTC_TimeTypeDef;
  RTC_DateTypeDef = record
    WeekDay, Month, Date, Year: Byte;
  end;
  PRTC_DateTypeDef = ^RTC_DateTypeDef;
  RTC_MspInitProc = procedure(hrtc: PRTC_HandleTypeDef);

const
  RTC = $58004000;
  RTC_HOURFORMAT_24 = 0;
  RTC_OUTPUT_DISABLE = 0;
  RTC_OUTPUT_POLARITY_HIGH = 0;
  RTC_OUTPUT_TYPE_OPENDRAIN = 0;
  RTC_OUTPUT_REMAP_NONE = 0;
  RTC_FORMAT_BIN = 0;
  RTC_FORMAT_BCD = 1;
  RTC_WEEKDAY_MONDAY = 1;
  RTC_MONTH_JUNE = $06;
  RTC_DAYLIGHTSAVING_NONE = 0;
  RTC_STOREOPERATION_RESET = 0;

var
  HAL_RTC_MspInitHook: RTC_MspInitProc;

function HAL_RTC_Init(hrtc: PRTC_HandleTypeDef): HAL_StatusTypeDef;
function HAL_RTC_GetTime(hrtc: PRTC_HandleTypeDef; sTime: PRTC_TimeTypeDef;
  Format: LongWord): HAL_StatusTypeDef;
function HAL_RTC_GetDate(hrtc: PRTC_HandleTypeDef; sDate: PRTC_DateTypeDef;
  Format: LongWord): HAL_StatusTypeDef;
function HAL_RTC_SetTime(hrtc: PRTC_HandleTypeDef; sTime: PRTC_TimeTypeDef;
  Format: LongWord): HAL_StatusTypeDef;
function HAL_RTC_SetDate(hrtc: PRTC_HandleTypeDef; sDate: PRTC_DateTypeDef;
  Format: LongWord): HAL_StatusTypeDef;

implementation

uses stm32h743xx, stm32h7xx_hal;

const
  RTC_TR = RTC + $00;
  RTC_DR = RTC + $04;
  RTC_CR = RTC + $08;
  RTC_ISR = RTC + $0C;
  RTC_PRER = RTC + $10;
  RTC_WPR = RTC + $24;
  RTC_SSR = RTC + $28;
  RTC_OR_REG = RTC + $4C;
  RTC_ISR_INIT = $80;
  RTC_ISR_INITF = $40;
  RTC_ISR_RSF = $20;
  RTC_CR_BYPSHAD = $20;
  RTC_TIMEOUT_VALUE = 1000;

function RTC_ByteToBcd2(Value: Byte): Byte; inline;
begin
  Result := ((Value div 10) shl 4) or (Value mod 10);
end;

function RTC_Bcd2ToByte(Value: Byte): Byte; inline;
begin
  Result := (Value shr 4) * 10 + (Value and 15);
end;

function ValidBCD(Value, Minimum, Maximum: Byte): Boolean; inline;
begin
  Result := ((Value and 15) <= 9) and (Value >= Minimum) and (Value <= Maximum);
end;

function RTC_WaitFlag(Mask: LongWord): Boolean;
var
  start: LongWord;
begin
  start := HAL_GetTick;
  repeat
    if (READ_REG(RTC_ISR) and Mask) <> 0 then
      Exit(True);
  until LongWord(HAL_GetTick - start) > RTC_TIMEOUT_VALUE;
  Result := False;
end;

function RTC_EnterInitMode: Boolean;
begin
  WRITE_REG(RTC_WPR, $CA);
  WRITE_REG(RTC_WPR, $53);
  MODIFY_REG(RTC_ISR, 0, RTC_ISR_INIT);
  Result := RTC_WaitFlag(RTC_ISR_INITF);
  if not Result then
  begin
    MODIFY_REG(RTC_ISR, RTC_ISR_INIT, 0);
    WRITE_REG(RTC_WPR, $FF);
  end;
end;

function RTC_ExitInitMode: HAL_StatusTypeDef;
begin
  MODIFY_REG(RTC_ISR, RTC_ISR_INIT, 0);
  Result := HAL_OK;
  if (READ_REG(RTC_CR) and RTC_CR_BYPSHAD) = 0 then
  begin
    MODIFY_REG(RTC_ISR, RTC_ISR_RSF, 0);
    if not RTC_WaitFlag(RTC_ISR_RSF) then
      Result := HAL_TIMEOUT;
  end;
  WRITE_REG(RTC_WPR, $FF);
end;

function HAL_RTC_Init(hrtc: PRTC_HandleTypeDef): HAL_StatusTypeDef;
begin
  if (hrtc = nil) or (hrtc^.Instance <> RTC) then
    Exit(HAL_ERROR);
  with hrtc^.Init do
  begin
    if (HourFormat <> RTC_HOURFORMAT_24) or (AsynchPrediv > $7F) or (SynchPrediv > $7FFF) or
       (OutPut <> RTC_OUTPUT_DISABLE) or (OutPutPolarity <> RTC_OUTPUT_POLARITY_HIGH) or
       (OutPutType <> RTC_OUTPUT_TYPE_OPENDRAIN) or (OutPutRemap <> RTC_OUTPUT_REMAP_NONE) then
      Exit(HAL_ERROR);
    if Assigned(HAL_RTC_MspInitHook) then
      HAL_RTC_MspInitHook(hrtc);
    if not RTC_EnterInitMode then
      Exit(HAL_TIMEOUT);
    MODIFY_REG(RTC_CR, $00700040, 0);
    WRITE_REG(RTC_PRER, SynchPrediv);
    WRITE_REG(RTC_PRER, SynchPrediv or (AsynchPrediv shl 16));
    MODIFY_REG(RTC_OR_REG, 3, 0);
  end;
  Result := RTC_ExitInitMode;
end;

function HAL_RTC_GetTime(hrtc: PRTC_HandleTypeDef; sTime: PRTC_TimeTypeDef;
  Format: LongWord): HAL_StatusTypeDef;
var
  value: LongWord;
begin
  if (hrtc = nil) or (hrtc^.Instance <> RTC) or (sTime = nil) or (Format > RTC_FORMAT_BCD) then
    Exit(HAL_ERROR);
  sTime^.SubSeconds := READ_REG(RTC_SSR);
  sTime^.SecondFraction := READ_REG(RTC_PRER) and $7FFF;
  value := READ_REG(RTC_TR);
  sTime^.Hours := Byte((value shr 16) and $3F);
  sTime^.Minutes := Byte((value shr 8) and $7F);
  sTime^.Seconds := Byte(value and $7F);
  sTime^.TimeFormat := Byte((value shr 22) and 1);
  if Format = RTC_FORMAT_BIN then
  begin
    sTime^.Hours := RTC_Bcd2ToByte(sTime^.Hours);
    sTime^.Minutes := RTC_Bcd2ToByte(sTime^.Minutes);
    sTime^.Seconds := RTC_Bcd2ToByte(sTime^.Seconds);
  end;
  Result := HAL_OK;
end;

function HAL_RTC_GetDate(hrtc: PRTC_HandleTypeDef; sDate: PRTC_DateTypeDef;
  Format: LongWord): HAL_StatusTypeDef;
var
  value: LongWord;
begin
  if (hrtc = nil) or (hrtc^.Instance <> RTC) or (sDate = nil) or (Format > RTC_FORMAT_BCD) then
    Exit(HAL_ERROR);
  { Read DR after GetTime to release the calendar shadow lock. }
  value := READ_REG(RTC_DR);
  sDate^.Year := Byte(value shr 16);
  sDate^.Month := Byte((value shr 8) and $1F);
  sDate^.Date := Byte(value and $3F);
  sDate^.WeekDay := Byte((value shr 13) and 7);
  if Format = RTC_FORMAT_BIN then
  begin
    sDate^.Year := RTC_Bcd2ToByte(sDate^.Year);
    sDate^.Month := RTC_Bcd2ToByte(sDate^.Month);
    sDate^.Date := RTC_Bcd2ToByte(sDate^.Date);
  end;
  Result := HAL_OK;
end;

function HAL_RTC_SetTime(hrtc: PRTC_HandleTypeDef; sTime: PRTC_TimeTypeDef;
  Format: LongWord): HAL_StatusTypeDef;
var
  Hours, Minutes, Seconds: Byte;
begin
  if (hrtc = nil) or (hrtc^.Instance <> RTC) or (sTime = nil) or (Format > RTC_FORMAT_BCD) then
    Exit(HAL_ERROR);
  if (sTime^.DayLightSaving <> RTC_DAYLIGHTSAVING_NONE) or
     (sTime^.StoreOperation <> RTC_STOREOPERATION_RESET) then
    Exit(HAL_ERROR);
  Hours := sTime^.Hours;
  Minutes := sTime^.Minutes;
  Seconds := sTime^.Seconds;
  if Format = RTC_FORMAT_BIN then
  begin
    if (Hours > 23) or (Minutes > 59) or (Seconds > 59) then
      Exit(HAL_ERROR);
    Hours := RTC_ByteToBcd2(Hours);
    Minutes := RTC_ByteToBcd2(Minutes);
    Seconds := RTC_ByteToBcd2(Seconds);
  end;
  if not (ValidBCD(Hours, 0, $23) and ValidBCD(Minutes, 0, $59) and ValidBCD(Seconds, 0, $59)) then
    Exit(HAL_ERROR);
  if not RTC_EnterInitMode then
    Exit(HAL_TIMEOUT);
  WRITE_REG(RTC_TR, (LongWord(Hours) shl 16) or (LongWord(Minutes) shl 8) or Seconds);
  MODIFY_REG(RTC_CR, 1 shl 18, 0);
  Result := RTC_ExitInitMode;
end;

function HAL_RTC_SetDate(hrtc: PRTC_HandleTypeDef; sDate: PRTC_DateTypeDef;
  Format: LongWord): HAL_StatusTypeDef;
var
  Year, Month, Date: Byte;
begin
  if (hrtc = nil) or (hrtc^.Instance <> RTC) or (sDate = nil) or (Format > RTC_FORMAT_BCD) then
    Exit(HAL_ERROR);
  if (sDate^.WeekDay = 0) or (sDate^.WeekDay > 7) then
    Exit(HAL_ERROR);
  Year := sDate^.Year;
  Month := sDate^.Month;
  Date := sDate^.Date;
  if Format = RTC_FORMAT_BIN then
  begin
    if (Year > 99) or (Month > 12) or (Date > 31) then
      Exit(HAL_ERROR);
    Year := RTC_ByteToBcd2(Year);
    Month := RTC_ByteToBcd2(Month);
    Date := RTC_ByteToBcd2(Date);
  end;
  if not (ValidBCD(Year, 0, $99) and ValidBCD(Month, 1, $12) and ValidBCD(Date, 1, $31)) then
    Exit(HAL_ERROR);
  if not RTC_EnterInitMode then
    Exit(HAL_TIMEOUT);
  WRITE_REG(RTC_DR, (LongWord(Year) shl 16) or (LongWord(sDate^.WeekDay) shl 13) or
    (LongWord(Month) shl 8) or Date);
  Result := RTC_ExitInitMode;
end;

end.
