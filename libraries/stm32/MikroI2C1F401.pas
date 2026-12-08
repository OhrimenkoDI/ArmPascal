unit MikroI2C1F401;
{$mode objfpc}{$H-}{$B-}{$J-}
{$if not (defined(FPC_MCU_STM32F401CC) or defined(FPC_MCU_STM32F401RC) or defined(FPC_MCU_STM32F401RE))}
  {$fatal MikroI2C1F401 requires an STM32F401CC/RC/RE target}
{$endif}

interface

type
  TF401I2CWriteResult = (i2c1Ok, i2c1Invalid, i2c1Busy, i2c1Nack,
                        i2c1ArbitrationLost, i2c1BusFault, i2c1Timeout);

const
  _GPIO_MODULE_I2C1_PB89: Byte = 0;

procedure I2C1_Init_Advanced(BusSpeed: LongWord; Module: Pointer);
function APCI2C1Write(Address: LongWord; Data: PByte; Count: LongWord): TF401I2CWriteResult;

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
  I2cDr = $40005410;
  I2cSr1 = $40005414;
  I2cSr2 = $40005418;
  I2cCcr = $4000541C;
  I2cTrise = $40005420;
  I2cFltr = $40005424;
  I2cEnable = 1;
  I2cStart = $0100;
  I2cStop = $0200;
  I2cIrqAndDma = $1F00;
  StartSent = $0001;
  AddressSent = $0002;
  ByteDone = $0004;
  TxEmpty = $0080;
  BusError = $0100;
  ArbitrationLost = $0200;
  NoAck = $0400;
  HwTimeout = $4000;
  ErrorFlags = $DF00; { SR1 error bits are cleared by writing zero. }
  Controller = 1;
  BusBusy = 2;
  PollLimit = 32768;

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

function WaitStatus(Wanted: LongWord): TF401I2CWriteResult;
var Attempts, Status, Errors: LongWord;
begin
  for Attempts := 1 to PollLimit do begin
    Status := LoadRegister(I2cSr1);
    Errors := Status and ErrorFlags;
    if Errors <> 0 then begin
      StoreRegister(I2cSr1, ErrorFlags and not Errors);
      if Errors and ArbitrationLost <> 0 then Exit(i2c1ArbitrationLost);
      if Errors and NoAck <> 0 then Exit(i2c1Nack);
      if Errors and HwTimeout <> 0 then Exit(i2c1Timeout);
      { ES0222/ES0299: clear a spurious BERR and continue in controller mode. }
      if (Errors <> BusError) or ((Wanted = StartSent) and (Status and StartSent = 0)) then
        Exit(i2c1BusFault);
    end;
    if Status and Wanted = Wanted then Exit(i2c1Ok);
  end;
  Result := i2c1Timeout;
end;

function FinishTransfer(Outcome: TF401I2CWriteResult): TF401I2CWriteResult;
var Attempts, Control: LongWord;
begin
  Result := Outcome;
  if Outcome = i2c1ArbitrationLost then Exit;
  if LoadRegister(I2cSr2) and Controller = 0 then begin
    if Outcome = i2c1Ok then Result := i2c1BusFault;
    Exit;
  end;
  Control := LoadRegister(I2cCr1);
  if Control and (I2cStart or I2cStop) <> 0 then Exit(i2c1Timeout);
  StoreRegister(I2cCr1, Control or I2cStop);
  for Attempts := 1 to PollLimit do
    if LoadRegister(I2cCr1) and I2cStop = 0 then Exit;
  Result := i2c1Timeout;
end;

function APCI2C1Write(Address: LongWord; Data: PByte; Count: LongWord): TF401I2CWriteResult;
var Control, BusState: LongWord;
begin
  if (Address < $08) or (Address > $77) or (Count = 0) or (Data = nil) then Exit(i2c1Invalid);
  if LoadRegister(I2c1Clock) = 0 then Exit(i2c1Invalid);
  Control := LoadRegister(I2cCr1);
  if Control and (I2cStart or I2cStop) <> 0 then Exit(i2c1Busy);
  if (Control <> I2cEnable) or (LoadRegister(I2cCr2) and I2cIrqAndDma <> 0) then Exit(i2c1Invalid);
  if LoadRegister(I2cSr2) and BusBusy <> 0 then Exit(i2c1Busy);

  StoreRegister(I2cCr1, Control or I2cStart);
  Result := WaitStatus(StartSent);
  if Result <> i2c1Ok then Exit(FinishTransfer(Result));
  StoreRegister(I2cDr, Address shl 1);
  Result := WaitStatus(AddressSent);
  if Result <> i2c1Ok then Exit(FinishTransfer(Result));
  BusState := LoadRegister(I2cSr2); { The SR1 read followed by SR2 clears ADDR. }
  if BusState and Controller = 0 then Exit(i2c1BusFault);

  while Count <> 0 do begin
    Result := WaitStatus(TxEmpty);
    if Result <> i2c1Ok then Exit(FinishTransfer(Result));
    StoreRegister(I2cDr, Data^);
    Inc(Data);
    Dec(Count);
  end;
  Result := FinishTransfer(WaitStatus(TxEmpty or ByteDone));
end;

end.
