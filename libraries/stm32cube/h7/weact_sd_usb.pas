{ Polled USB FS mass storage. Open the media before starting. }
unit weact_sd_usb;
{$mode objfpc}{$H-}{$J-}

interface

uses stm32h7_usb_fs, stm32h7xx_hal_def;

const
  UsbProduct = 'ArmPascal SDHC';
  SerialTemplate = '040000000000';

{$I weact_msc_usb.inc}
end.
