{ Polled USB FS mass storage. Open the media before starting. }
unit weact_nor_usb;
{$mode objfpc}{$H-}{$J-}
{$define DUAL_NOR}

interface

uses stm32h7_usb_fs, stm32h7xx_hal_def;

const
  UsbProduct = 'ArmPascal Dual NOR';
  SerialTemplate = '060000000000';

{$I weact_msc_usb.inc}
end.
