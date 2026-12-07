unit MikroGPIOF401;
{$mode objfpc}{$H-}{$R-}{$Q-}
interface
{$ifndef FPC_MCU_STM32F401CC}
{$ifndef FPC_MCU_STM32F401RC}
{$ifndef FPC_MCU_STM32F401RE}
{$fatal MikroGPIOF401 requires a verified STM32F401CC/RC/RE target}
{$endif}{$endif}{$endif}

const
  _GPIO_PINMASK_0 = $0001; _GPIO_PINMASK_1 = $0002;
  _GPIO_PINMASK_2 = $0004; _GPIO_PINMASK_3 = $0008;
  _GPIO_PINMASK_4 = $0010; _GPIO_PINMASK_5 = $0020;
  _GPIO_PINMASK_6 = $0040; _GPIO_PINMASK_7 = $0080;
  _GPIO_PINMASK_8 = $0100; _GPIO_PINMASK_9 = $0200;
  _GPIO_PINMASK_10 = $0400; _GPIO_PINMASK_11 = $0800;
  _GPIO_PINMASK_12 = $1000; _GPIO_PINMASK_13 = $2000;
  _GPIO_PINMASK_14 = $4000; _GPIO_PINMASK_15 = $8000;
  _GPIO_PINMASK_LOW = $00FF;
  _GPIO_PINMASK_HIGH = $FF00;
  _GPIO_PINMASK_ALL = $FFFF;
var
  GPIOA_BASE: LongWord absolute $40020000;
  GPIOB_BASE: LongWord absolute $40020400;
  GPIOC_BASE: LongWord absolute $40020800;

procedure GPIO_Digital_Input(Port: Pointer; PinMask: LongWord);
procedure GPIO_Digital_Output(Port: Pointer; PinMask: LongWord);

implementation

function LoadRegister(Address: LongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

procedure StoreRegister(Address, Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

procedure SetField(Address, ClearMask, SetMask: LongWord);
var Prior: LongWord;
begin
  Prior := LoadRegister(Address);
  StoreRegister(Address, (Prior and not ClearMask) or SetMask);
end;

procedure Configure(Port: Pointer; PinMask: LongWord; OutputMode: Boolean);
var Address, EnableMask, ClockState, Index, SingleMask, PairMask: LongWord;
begin
  Address := LongWord(Port);
  case Address of
    $40020000: EnableMask := 1;
    $40020400: EnableMask := 2;
    $40020800: EnableMask := 4;
  else
    Halt(205);
  end;
  if PinMask > $FFFF then Halt(205);
  ClockState := LoadRegister($40023830);
  StoreRegister($40023830, ClockState or EnableMask);
  { Readback after enabling AHB1 clock, as in the ST RCC enable sequence. }
  ClockState := LoadRegister($40023830);
  for Index := 0 to 15 do begin
    SingleMask := LongWord(1) shl Index;
    if (PinMask and SingleMask) <> 0 then begin
      PairMask := LongWord(3) shl (Index * 2);
      if OutputMode then begin
        SetField(Address, PairMask, LongWord(1) shl (Index * 2));
        SetField(Address + 8, PairMask, PairMask);
        SetField(Address + 4, SingleMask, 0);
      end else
        SetField(Address, PairMask, 0);
      { Uniform floating policy, including LOW/HIGH/ALL masks. }
      SetField(Address + 12, PairMask, 0);
    end;
  end;
end;

procedure GPIO_Digital_Input(Port: Pointer; PinMask: LongWord);
begin
  Configure(Port, PinMask, False);
end;

procedure GPIO_Digital_Output(Port: Pointer; PinMask: LongWord);
begin
  Configure(Port, PinMask, True);
end;

end.
