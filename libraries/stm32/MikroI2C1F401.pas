unit MikroI2C1F401;
{$mode objfpc}{$H-}{$B-}{$J-}
{$if not (defined(FPC_MCU_STM32F401CC) or defined(FPC_MCU_STM32F401RC) or defined(FPC_MCU_STM32F401RE))}
  {$fatal MikroI2C1F401 requires an STM32F401CC/RC/RE target}
{$endif}

interface

const
  _GPIO_MODULE_I2C1_PB89: Byte = 0;

procedure I2C1_Init_Advanced(BusSpeed: LongWord; Module: Pointer);

implementation

uses MikroClockF401;

const
  GpioBClock = $42470604; { RCC_AHB1ENR bit 1. }
  I2c1Clock = $42470854; { RCC_APB1ENR bit 21. }
  GpioB = $40020400;
  Pins = $00000300;
  PinFields = $000F0000;
  PinAlternate = $000000FF;
  I2cCr1 = $40005400;
  I2cCr2 = $40005404;
  I2cOar1 = $40005408;
  I2cOar2 = $4000540C;
  I2cCcr = $4000541C;
  I2cTrise = $40005420;
  I2cFltr = $40005424;
  I2cEnable = 1;

function LoadRegister(Address: LongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

procedure StoreRegister(Address, Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

procedure CompleteClockEnable; assembler; nostackframe;
asm
  dsb
end;

procedure UpdateField(Address, Mask, Value: LongWord);
begin
  StoreRegister(Address, (LoadRegister(Address) and not Mask) or Value);
end;

procedure I2C1_Init_Advanced(BusSpeed: LongWord; Module: Pointer);
var ApbHz, ClockMHz: LongWord;
begin
  if (BusSpeed <> 100000) or (Module <> @_GPIO_MODULE_I2C1_PB89) then Halt(211);
  ApbHz := APCReadF401Apb1Clock;
  ClockMHz := ApbHz div 1000000;
  if (ClockMHz < 2) or (ClockMHz > 42) or (ApbHz <> ClockMHz * 1000000) then Halt(211);

  StoreRegister(GpioBClock, 1);
  StoreRegister(I2c1Clock, 1);
  CompleteClockEnable;
  if LoadRegister(I2cCr1) and I2cEnable <> 0 then Halt(211);

  UpdateField(GpioB+$04, Pins, Pins); { Open drain. }
  UpdateField(GpioB+$08, PinFields, $00050000); { Medium slew rate. }
  UpdateField(GpioB+$0C, PinFields, 0); { External pull-ups. }
  UpdateField(GpioB+$24, PinAlternate, $44); { AF4 for PB8 and PB9. }
  UpdateField(GpioB, PinFields, $000A0000);

  StoreRegister(I2cCr1, 0);
  StoreRegister(I2cCr2, ClockMHz);
  StoreRegister(I2cOar1, $4000); { Bit 14 must be written as one. }
  StoreRegister(I2cOar2, 0);
  StoreRegister(I2cCcr, ClockMHz * 5); { PCLK1 / (2 * 100000). }
  StoreRegister(I2cTrise, ClockMHz + 1);
  StoreRegister(I2cFltr, 0);
  StoreRegister(I2cCr1, I2cEnable);
end;

end.
