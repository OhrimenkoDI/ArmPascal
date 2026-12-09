unit MikroPWMGozF767;
{$mode objfpc}{$H-}{$B-}
{$ifndef FPC_MCU_STM32F767ZI}
  {$fatal MikroPWMGozF767 requires STM32F767ZI}
{$endif}

interface

const
  _PWM_CHANNEL1 = 0;
  _PWM_CHANNEL2 = 1;
  _PWM_CHANNEL3 = 2;
  _PWM_CHANNEL4 = 3;
  _PWM_NON_INVERTED = 0;
  _PWM_INVERTED = 1;

  _GPIO_MODULE_TIM1_PA9: LongWord = $109;
  _GPIO_MODULE_TIM1_PB14: LongWord = $11E;
  _GPIO_MODULE_TIM2_PA5: LongWord = $105;
  _GPIO_MODULE_TIM3_PA6: LongWord = $206;
  _GPIO_MODULE_TIM3_PC6: LongWord = $226;
  _GPIO_MODULE_TIM3_PC7: LongWord = $227;
  _GPIO_MODULE_TIM3_PB0: LongWord = $210;
  _GPIO_MODULE_TIM3_PC9: LongWord = $229;
  _GPIO_MODULE_TIM4_PB6: LongWord = $216;
  _GPIO_MODULE_TIM5_PA0: LongWord = $200;
{$ifdef APC_G2T_ENCODER_PINS}
  _GPIO_MODULE_TIM1_PE9: LongWord = $149;
  _GPIO_MODULE_TIM1_PE11: LongWord = $14B;
  _GPIO_MODULE_TIM8_PC6: LongWord = $326;
  _GPIO_MODULE_TIM8_PC7: LongWord = $327;
  _GPIO_MODULE_TIM3_PB4: LongWord = $214;
  _GPIO_MODULE_TIM3_PB5: LongWord = $215;
  _GPIO_MODULE_TIM4_PD12: LongWord = $23C;
  _GPIO_MODULE_TIM4_PD13: LongWord = $23D;
{$endif}
  _GPIO_MODULE_TIM9_PE5: LongWord = $345;
  _GPIO_MODULE_TIM9_PE6: LongWord = $346;

function PWM_TIM1_Init(Frequency: LongWord): Word;
procedure PWM_TIM1_Start(Channel: Byte; Module: Pointer);
procedure PWM_TIM1_Set_Duty(Duty: Word; Inverted, Channel: Byte);
procedure PWM_TIM2_Start(Channel: Byte; Module: Pointer);
procedure PWM_TIM3_Start(Channel: Byte; Module: Pointer);
procedure PWM_TIM4_Start(Channel: Byte; Module: Pointer);
procedure PWM_TIM5_Start(Channel: Byte; Module: Pointer);
procedure PWM_TIM9_Start(Channel: Byte; Module: Pointer);
procedure GPIO_Alternate_Function_Enable(Module: Pointer);
procedure ConfigureSPI3Pins;

implementation

uses MikroDelayF767;

const
  RccAhb1Enable = $40023830;
  RccApb2Enable = $40023844;
  RccDedicatedClock = $4002388C;
  TimerPrescalerMode = 1 shl 24;
  GpioA = $40020000;
  GpioB = $40020400;
  GpioC = $40020800;
  GpioD = $40020C00;
  GpioE = $40021000;
  Tim1 = $40010000;
  Tim2 = $40000000;
  Tim3 = $40000400;
  Tim4 = $40000800;
  Tim5 = $40000C00;
  Tim9 = $40014000;
  TimMode1 = $18;
  TimCaptureEnable = $20;
  TimPrescaler = $28;
  TimAutoReload = $2C;
  TimCompare2 = $38;
  TimBreakDeadTime = $44;

function LoadRegister(Address: LongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

procedure StoreRegister(Address, Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

procedure SetField(Address, ClearMask, SetBits: LongWord);
begin
  StoreRegister(Address, (LoadRegister(Address) and not ClearMask) or SetBits);
end;

procedure ClearThenSet(Address, ClearMask, SetBits: LongWord);
begin
  SetField(Address, ClearMask, 0);
  SetField(Address, 0, SetBits);
end;

procedure ConfigureAlternatePin(Port, ClockMask, Pin, Alternate: LongWord);
var PairShift, PairMask, AFR, Shift, AFMask: LongWord;
begin
  SetField(RccAhb1Enable, 0, ClockMask);
  LoadRegister(RccAhb1Enable);
  PairShift := Pin * 2;
  PairMask := LongWord(3) shl PairShift;
  ClearThenSet(Port, PairMask, LongWord(2) shl PairShift);
  ClearThenSet(Port + 8, PairMask, PairMask);
  ClearThenSet(Port + 4, LongWord(1) shl Pin, 0);
  ClearThenSet(Port + 12, PairMask, 0);
  AFR := Port + $20 + (Pin shr 3) * 4;
  Shift := (Pin and 7) * 4;
  AFMask := LongWord(15) shl Shift;
  ClearThenSet(AFR, AFMask, 0);
  ClearThenSet(AFR, AFMask, Alternate shl Shift);
end;

procedure ConfigureSPI3Pins;
begin
  ConfigureAlternatePin(GpioC,4,10,6);
  ConfigureAlternatePin(GpioB,2,4,6);
  ConfigureAlternatePin(GpioB,2,2,7);
end;

procedure GPIO_Alternate_Function_Enable(Module: Pointer);
begin
  if Module = @_GPIO_MODULE_TIM1_PA9 then ConfigureAlternatePin(GpioA,1,9,1)
  else if Module = @_GPIO_MODULE_TIM1_PB14 then ConfigureAlternatePin(GpioB,2,14,1)
  else if Module = @_GPIO_MODULE_TIM2_PA5 then ConfigureAlternatePin(GpioA,1,5,1)
  else if Module = @_GPIO_MODULE_TIM3_PA6 then ConfigureAlternatePin(GpioA,1,6,2)
  else if Module = @_GPIO_MODULE_TIM3_PC6 then ConfigureAlternatePin(GpioC,4,6,2)
  else if Module = @_GPIO_MODULE_TIM3_PC7 then ConfigureAlternatePin(GpioC,4,7,2)
  else if Module = @_GPIO_MODULE_TIM3_PB0 then ConfigureAlternatePin(GpioB,2,0,2)
  else if Module = @_GPIO_MODULE_TIM3_PC9 then ConfigureAlternatePin(GpioC,4,9,2)
  else if Module = @_GPIO_MODULE_TIM4_PB6 then ConfigureAlternatePin(GpioB,2,6,2)
  else if Module = @_GPIO_MODULE_TIM5_PA0 then ConfigureAlternatePin(GpioA,1,0,2)
{$ifdef APC_G2T_ENCODER_PINS}
  else if Module = @_GPIO_MODULE_TIM1_PE9 then ConfigureAlternatePin(GpioE,16,9,1)
  else if Module = @_GPIO_MODULE_TIM1_PE11 then ConfigureAlternatePin(GpioE,16,11,1)
  else if Module = @_GPIO_MODULE_TIM8_PC6 then ConfigureAlternatePin(GpioC,4,6,3)
  else if Module = @_GPIO_MODULE_TIM8_PC7 then ConfigureAlternatePin(GpioC,4,7,3)
  else if Module = @_GPIO_MODULE_TIM3_PB4 then ConfigureAlternatePin(GpioB,2,4,2)
  else if Module = @_GPIO_MODULE_TIM3_PB5 then ConfigureAlternatePin(GpioB,2,5,2)
  else if Module = @_GPIO_MODULE_TIM4_PD12 then ConfigureAlternatePin(GpioD,8,12,2)
  else if Module = @_GPIO_MODULE_TIM4_PD13 then ConfigureAlternatePin(GpioD,8,13,2)
{$endif}
  else Halt(205);
end;

function PWM_TIM1_Init(Frequency: LongWord): Word;
var AhbHz, Apb1Hz, Apb2Hz, TimerHz, Ticks, Prescaler: LongWord;
begin
  if Frequency = 0 then Halt(205);
  if LoadRegister(RccDedicatedClock) and TimerPrescalerMode <> 0 then Halt(205);
  APCReadF767Clock(AhbHz, Apb1Hz, Apb2Hz);
  if Apb2Hz = 0 then Halt(219);
  TimerHz := Apb2Hz;
  if Apb2Hz <> AhbHz then TimerHz := Apb2Hz * 2;
  Ticks := TimerHz div Frequency;
  Prescaler := Ticks div 65535;
  Result := Ticks div (Prescaler + 1);
  SetField(RccApb2Enable, 0, 1);
  LoadRegister(RccApb2Enable);
  SetField(Tim1, 16, 0);
  StoreRegister(Tim1 + TimPrescaler, Prescaler);
  StoreRegister(Tim1 + TimAutoReload, Result);
end;

procedure StartChannel1(Peripheral: LongWord; Module: Pointer);
begin
  GPIO_Alternate_Function_Enable(Module);
  SetField(Peripheral + TimCaptureEnable, 0, 1);
  if Peripheral = Tim1 then SetField(Peripheral + TimBreakDeadTime, 0, $8000);
  SetField(Peripheral + TimMode1, not LongWord($E4), 0);
  SetField(Peripheral + TimMode1, 0, $60);
  SetField(Peripheral, 0, 1);
end;

procedure PWM_TIM1_Start(Channel: Byte; Module: Pointer);
begin
  if (Channel <> _PWM_CHANNEL1) or (Module <> @_GPIO_MODULE_TIM1_PA9) then Halt(205);
  StartChannel1(Tim1, Module);
end;

procedure PWM_TIM1_Set_Duty(Duty: Word; Inverted, Channel: Byte);
const
  CapturePolarity2 = 1 shl 5;
begin
  if (Channel <> _PWM_CHANNEL2) or (Inverted > _PWM_INVERTED) then Halt(205);
  SetField(Tim1 + TimCaptureEnable, CapturePolarity2, LongWord(Inverted) shl 5);
  StoreRegister(Tim1 + TimCompare2, Duty);
end;

procedure PWM_TIM2_Start(Channel: Byte; Module: Pointer);
begin
  if (Channel <> _PWM_CHANNEL1) or (Module <> @_GPIO_MODULE_TIM2_PA5) then Halt(205);
  StartChannel1(Tim2, Module);
end;

procedure PWM_TIM3_Start(Channel: Byte; Module: Pointer);
var ModeAddress, Shift: LongWord;
begin
  if (Channel = _PWM_CHANNEL1) and (Module = @_GPIO_MODULE_TIM3_PA6) then
  begin
    StartChannel1(Tim3, Module);
    Exit;
  end;
  case Channel of
    _PWM_CHANNEL1: if Module <> @_GPIO_MODULE_TIM3_PC6 then Halt(205);
    _PWM_CHANNEL2: if Module <> @_GPIO_MODULE_TIM3_PC7 then Halt(205);
    _PWM_CHANNEL3: if Module <> @_GPIO_MODULE_TIM3_PB0 then Halt(205);
    _PWM_CHANNEL4: if Module <> @_GPIO_MODULE_TIM3_PC9 then Halt(205);
    else Halt(205);
  end;
  GPIO_Alternate_Function_Enable(Module);
  SetField(Tim3 + TimCaptureEnable, 0, LongWord(1) shl (4 * Channel));
  ModeAddress := Tim3 + TimMode1 + (Channel shr 1) * 4;
  Shift := (Channel and 1) * 8;
  SetField(ModeAddress, LongWord($73) shl Shift, LongWord($60) shl Shift);
  SetField(Tim3, 0, 1);
end;

procedure PWM_TIM4_Start(Channel: Byte; Module: Pointer);
begin
  if (Channel <> _PWM_CHANNEL1) or (Module <> @_GPIO_MODULE_TIM4_PB6) then Halt(205);
  StartChannel1(Tim4, Module);
end;

procedure PWM_TIM5_Start(Channel: Byte; Module: Pointer);
begin
  if (Channel <> _PWM_CHANNEL1) or (Module <> @_GPIO_MODULE_TIM5_PA0) then Halt(205);
  StartChannel1(Tim5, Module);
end;

procedure PWM_TIM9_Start(Channel: Byte; Module: Pointer);
var Pin, CaptureMask, ModeMask, ModeBits: LongWord;
begin
  if (Channel = _PWM_CHANNEL1) and (Module = @_GPIO_MODULE_TIM9_PE5) then
  begin
    Pin := 5;
    CaptureMask := $01;
    ModeMask := $E4;
    ModeBits := $60;
  end
  else if (Channel = _PWM_CHANNEL2) and (Module = @_GPIO_MODULE_TIM9_PE6) then
  begin
    Pin := 6;
    CaptureMask := $10;
    ModeMask := $E4FF;
    ModeBits := $6000;
  end
  else
    Halt(205);
  ConfigureAlternatePin(GpioE, 1 shl 4, Pin, 3);
  SetField(Tim9 + TimCaptureEnable, 0, CaptureMask);
  ClearThenSet(Tim9 + TimMode1, not ModeMask, ModeBits);
  SetField(Tim9, 0, 1);
end;

end.
