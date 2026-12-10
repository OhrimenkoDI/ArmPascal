unit MikroI2CInitH743;
{$mode objfpc}{$H-}{$B-}{$J-}
{$if not defined(FPC_MCU_STM32H743VI)}
  {$fatal MikroI2CInitH743 requires STM32H743VI}
{$endif}

interface

const
  END_MODE_RESTART = 0;
  END_MODE_STOP = 1;
  _GPIO_MODULE_I2C1_PB89: LongWord = $0489;
  _GPIO_MODULE_I2C2_PB10_11: LongWord = $04AB;
  _GPIO_MODULE_I2C4_PD12_13: LongWord = $04CD;

procedure I2C1_Init_Advanced(BusSpeed: LongWord; Module: Pointer);
procedure I2C2_Init_Advanced(BusSpeed: LongWord; Module: Pointer);
procedure I2C4_Init_Advanced(BusSpeed: LongWord; Module: Pointer);

implementation

uses MikroClockTreeH7, MikroCompat;

const
  RCC_BASE = $58024400;
  GPIO_BASE = $58020000;
  HSE_HZ = 25000000;
  I2C1_BASE = $40005400;
  I2C2_BASE = $40005800;
  I2C4_BASE = $58001C00;

procedure ChangeField(Address, ClearMask, SetMask: LongWord);
var RegisterWord: PLongWord;
begin
  RegisterWord := PLongWord(Address);
  __APCVolatileStore32(RegisterWord, (__APCVolatileLoad32(RegisterWord) and not ClearMask) or SetMask);
end;

procedure EnableClock(Address, Mask: LongWord);
begin
  ChangeField(Address, 0, Mask);
  __APCVolatileLoad32(PLongWord(Address));
end;

procedure ConfigurePin(Port: LongWord; Pin: Byte);
var ModeShift, AFShift, AFRegister: LongWord;
begin
  ModeShift := 2*Pin;
  AFShift := 4*(Pin and 7);
  AFRegister := Port+$20+4*(Pin shr 3);
  ChangeField(Port+$04, 0, LongWord(1) shl Pin); { Open drain. }
  ChangeField(Port+$08, LongWord(3) shl ModeShift, LongWord(2) shl ModeShift);
  ChangeField(Port+$0C, LongWord(3) shl ModeShift, 0); { External pull-ups. }
  ChangeField(AFRegister, LongWord($F) shl AFShift, LongWord(4) shl AFShift);
  ChangeField(Port, LongWord(3) shl ModeShift, LongWord(2) shl ModeShift);
end;

function StandardTiming(ClockHz: LongWord): LongWord;
var Prescaler, Phase, Setup, Hold: LongWord;
    TicksPerSecond: QWord;
begin
  for Prescaler := 0 to 15 do begin
    TicksPerSecond := QWord(Prescaler+1)*1000000000;
    { 5 us per phase before analog-filter and synchronization delays.
      SCLDEL allows 1 us rise plus 250 ns data setup.
      SDADEL is at least 300 ns for standard-mode fall and hold. }
    Phase := (QWord(ClockHz)*5000+TicksPerSecond-1) div TicksPerSecond;
    Setup := (QWord(ClockHz)*1250+TicksPerSecond-1) div TicksPerSecond;
    Hold := (QWord(ClockHz)*300+TicksPerSecond-1) div TicksPerSecond;
    if (Phase>=2) and (Phase<=256) and (Setup>=1) and (Setup<=16) and (Hold<=15) then begin
      Result := (Prescaler shl 28) or ((Setup-1) shl 20) or (Hold shl 16)
                or ((Phase-1) shl 8) or (Phase-1);
      Exit;
    end;
  end;
  Halt(215);
end;

procedure InitI2C(Base, PortIndex, SclPin, SdaPin, ClockOffset, ClockMask,
                  KernelOffset, KernelMask, BusSpeed: LongWord);
var Tree: TH7ClockTree;
    Frequency, Timing, Port: LongWord;
begin
  if BusSpeed<>100000 then Halt(215);
  if (__APCVolatileLoad32(PLongWord(RCC_BASE+KernelOffset)) and KernelMask<>0)
      or not APCReadH7Clocks(HSE_HZ,Tree) then Halt(215);
  if Base=I2C4_BASE then Frequency := Tree.Apb4Hz else Frequency := Tree.Apb1Hz;
  Timing := StandardTiming(Frequency);

  EnableClock(RCC_BASE+$E0,LongWord(1) shl PortIndex);
  EnableClock(RCC_BASE+ClockOffset,ClockMask);
  Port := GPIO_BASE+PortIndex*$400;
  ConfigurePin(Port,SclPin);
  ConfigurePin(Port,SdaPin);
  __APCVolatileStore32(PLongWord(Base),0);
  while __APCVolatileLoad32(PLongWord(Base)) and 1<>0 do begin end;
  __APCVolatileStore32(PLongWord(Base+$04),0);
  __APCVolatileStore32(PLongWord(Base+$08),0);
  __APCVolatileStore32(PLongWord(Base+$0C),0);
  __APCVolatileStore32(PLongWord(Base+$10),Timing);
  __APCVolatileStore32(PLongWord(Base+$1C),$3F38);
  __APCVolatileStore32(PLongWord(Base),1);
end;

procedure I2C1_Init_Advanced(BusSpeed: LongWord; Module: Pointer);
begin
  if Module<>@_GPIO_MODULE_I2C1_PB89 then Halt(215);
  InitI2C(I2C1_BASE,1,8,9,$E8,1 shl 21,$54,$3000,BusSpeed);
end;

procedure I2C2_Init_Advanced(BusSpeed: LongWord; Module: Pointer);
begin
  if Module<>@_GPIO_MODULE_I2C2_PB10_11 then Halt(215);
  InitI2C(I2C2_BASE,1,10,11,$E8,1 shl 22,$54,$3000,BusSpeed);
end;

procedure I2C4_Init_Advanced(BusSpeed: LongWord; Module: Pointer);
begin
  if Module<>@_GPIO_MODULE_I2C4_PD12_13 then Halt(215);
  InitI2C(I2C4_BASE,3,12,13,$F4,1 shl 7,$58,$0300,BusSpeed);
end;

end.
