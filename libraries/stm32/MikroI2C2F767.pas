unit MikroI2C2F767;
{$mode objfpc}{$H-}{$B-}{$J-}
{$ifndef FPC_MCU_STM32F767ZI}
  {$fatal MikroI2C2F767 requires STM32F767ZI}
{$endif}

interface

const
  _GPIO_MODULE_I2C2_PF10: Byte = 0;
  END_MODE_RESTART = 0;
  END_MODE_STOP = 1;
  _I2C_TIMEOUT_RD = 3;
  _I2C_TIMEOUT_WR = 4;
  _I2C_TIMEOUT_INIT = 5;

procedure I2C2_Init_Advanced(BusSpeed: LongWord; Module: Pointer);
function I2C2_Start: Byte;
function I2C2_Write(Address: Word; Data: PByte; Count, EndMode: Byte): Byte;
procedure I2C2_Read(Address: Word; Data: PByte; Count, EndMode: Byte);

implementation

const
  RccCr = $40023800;
  RccAhb1Enr = $40023830;
  RccApb1Enr = $40023840;
  RccDckCfgr2 = $40023890;
  HsiOn = 1;
  HsiReady = 2;
  GpioFClock = $20;
  I2c2Clock = $00400000;
  I2c2ClockSelect = $000C0000;
  I2c2ClockHsi = $00080000;
  GpioF = $40021400;
  I2cCr1 = $40005800;
  I2cCr2 = $40005804;
  I2cTiming = $40005810;
  I2cIsr = $40005818;
  I2cIcr = $4000581C;
  I2cRxDr = $40005824;
  I2cTxDr = $40005828;
  Timing100k = $00303D5D;
  Enable = $0001;
  FilterDisable = $1000;
  Cr1Mask = $00FFDFFF;
  DmaEnable = $C000;
  TxReady = $0002;
  RxReady = $0004;
  StopDetected = $0020;
  TransferComplete = $0040;
  ArbitrationLost = $0200;
  TransferErrors = $3F10;
  BusBusy = $8000;
  ReadDirection = $0400;
  SendStart = $2000;
  SendStop = $4000;
  AutomaticStop = $02000000;
  PollLimit = 32768;

function LoadRegister(Address: LongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

procedure StoreRegister(Address, Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

procedure UpdateField(Address, Mask, Value: LongWord);
begin
  StoreRegister(Address, (LoadRegister(Address) and not Mask) or Value);
end;

function WaitMasked(Address, Mask, Value: LongWord): Boolean;
var Attempt: LongWord;
begin
  for Attempt := 1 to PollLimit do
    if LoadRegister(Address) and Mask = Value then Exit(True);
  Result := False;
end;

procedure I2C2_Init_Advanced(BusSpeed: LongWord; Module: Pointer);
var Control: LongWord;
begin
  if (BusSpeed <> 100000) or (Module <> @_GPIO_MODULE_I2C2_PF10) then Halt(211);
  if LoadRegister(RccCr) and HsiReady = 0 then begin
    UpdateField(RccCr, HsiOn, HsiOn);
    if not WaitMasked(RccCr, HsiReady, HsiReady) then Exit;
  end;

  UpdateField(RccApb1Enr, I2c2Clock, I2c2Clock);
  UpdateField(RccDckCfgr2, I2c2ClockSelect, I2c2ClockHsi);
  UpdateField(RccAhb1Enr, GpioFClock, GpioFClock);
  if LoadRegister(RccAhb1Enr) and GpioFClock = 0 then Exit;

  UpdateField(GpioF+$04, $03, $03); { PF1 SCL, PF0 SDA, open drain. }
  UpdateField(GpioF+$08, $0F, $0F); { Very high speed from the original module. }
  UpdateField(GpioF+$0C, $0F, 0);   { External pull-ups. }
  UpdateField(GpioF+$20, $FF, $44);
  UpdateField(GpioF, $0F, $0A);

  Control := LoadRegister(I2cCr1) and Cr1Mask and not LongWord(Enable);
  StoreRegister(I2cCr1, Control);
  if not WaitMasked(I2cCr1, Enable, 0) then Exit;
  Control := (Control and not LongWord($1F00)) or FilterDisable;
  StoreRegister(I2cCr1, Control);
  StoreRegister(I2cTiming, Timing100k);
  StoreRegister(I2cCr1, Control or Enable);
end;

function I2C2_Start: Byte;
begin
  Result := Byte((LoadRegister(I2cIsr) and TxReady) shr 1);
end;

function WaitStatus(Wanted: LongWord; out Status: LongWord): Boolean;
var Attempt: LongWord;
begin
  for Attempt := 1 to PollLimit do begin
    Status := LoadRegister(I2cIsr);
    if Status and TransferErrors <> 0 then Exit(False);
    if Status and Wanted <> 0 then Exit(True);
    if Status and StopDetected <> 0 then Exit(False);
  end;
  Result := False;
end;

procedure AbortTransfer(Status, Control: LongWord);
begin
  if (Status and (BusBusy or StopDetected or ArbitrationLost)) = BusBusy then begin
    StoreRegister(I2cCr2, SendStop);
    if not WaitMasked(I2cIsr, StopDetected, StopDetected) then begin
      StoreRegister(I2cCr1, Control and not LongWord(Enable));
      StoreRegister(I2cCr1, Control);
    end;
  end;
  Status := LoadRegister(I2cIsr) and (StopDetected or TransferErrors);
  if Status <> 0 then StoreRegister(I2cIcr, Status);
end;

function Transfer(Address: Word; Data: PByte; Count, EndMode: Byte;
                  Reading: Boolean): Boolean;
var Status, Control, Request, Ready, Complete: LongWord;
begin
  Result := False;
  if (Address > $7F) or (EndMode > END_MODE_STOP) or
     ((Count <> 0) and (Data = nil)) or (Reading and (Count = 0)) then Exit;
  Control := LoadRegister(I2cCr1) and Cr1Mask;
  if Control and Enable = 0 then Exit;
  Status := LoadRegister(I2cIsr);
  { TC with BUSY is the soft-end boundary for a repeated start. }
  if Status and (BusBusy or TransferComplete) = BusBusy then Exit;
  Status := Status and (StopDetected or TransferErrors);
  if Status <> 0 then StoreRegister(I2cIcr, Status);

  if Control and DmaEnable <> 0 then
    StoreRegister(I2cCr1, Control and not LongWord(DmaEnable));

  Request := (LongWord(Address) shl 1) or (LongWord(Count) shl 16) or SendStart;
  if Reading then begin
    Request := Request or ReadDirection;
    Ready := RxReady;
  end else
    Ready := TxReady;
  if EndMode = END_MODE_STOP then begin
    Request := Request or AutomaticStop;
    Complete := StopDetected;
  end else
    Complete := TransferComplete;
  StoreRegister(I2cCr2, Request);

  while Count <> 0 do begin
    if not WaitStatus(Ready, Status) then Break;
    if Reading then
      Data^ := Byte(LoadRegister(I2cRxDr))
    else
      StoreRegister(I2cTxDr, Data^);
    Inc(Data);
    Dec(Count);
  end;
  if Count = 0 then Result := WaitStatus(Complete, Status);
  if not Result then
    AbortTransfer(Status, Control and not LongWord(DmaEnable))
  else if EndMode = END_MODE_STOP then
    StoreRegister(I2cIcr, StopDetected);

  if Control and DmaEnable <> 0 then StoreRegister(I2cCr1, Control);
end;

function I2C2_Write(Address: Word; Data: PByte; Count, EndMode: Byte): Byte;
begin
  Result := Ord(not Transfer(Address, Data, Count, EndMode, False));
end;

procedure I2C2_Read(Address: Word; Data: PByte; Count, EndMode: Byte);
begin
  Transfer(Address, Data, Count, EndMode, True);
end;

end.
