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
  _GPIO_CFG_MODE_INPUT = $02;
  _GPIO_CFG_MODE_OUTPUT = $04;
  _GPIO_CFG_OTYPE_PP = $10;
  _GPIO_CFG_OTYPE_OD = $20;
  _GPIO_CFG_PULL_NO = $40;
  _GPIO_CFG_PULL_UP = $80;
  _GPIO_CFG_PULL_DOWN = $100;
  _GPIO_CFG_SPEED_LOW = $000;
  _GPIO_CFG_SPEED_MEDIUM = $200;
  _GPIO_CFG_SPEED_FAST = $400;
  _GPIO_CFG_SPEED_HIGH = $800;
  _GPIO_CFG_SPEED_MAX = $80000;
  _GPIO_CFG_SPEED_2MHZ = _GPIO_CFG_SPEED_LOW;
  _GPIO_CFG_SPEED_10MHZ = _GPIO_CFG_SPEED_MEDIUM;
  _GPIO_CFG_SPEED_50MHZ = _GPIO_CFG_SPEED_FAST;
  _GPIO_CFG_SPEED_100MHZ = _GPIO_CFG_SPEED_HIGH;
var
  GPIOA_BASE: LongWord absolute $40020000;
  GPIOB_BASE: LongWord absolute $40020400;
  GPIOC_BASE: LongWord absolute $40020800;

procedure GPIO_Digital_Input(Port: Pointer; PinMask: LongWord);
procedure GPIO_Digital_Output(Port: Pointer; PinMask: LongWord);
procedure GPIO_Config(Port: Pointer; PinMask, Options: LongWord);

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

procedure Configure(Port: Pointer; PinMask, Mode, Drive, Speed, Pull: LongWord; ModeLast: Boolean);
var Address, EnableMask, ClockState, Index, SingleMask, PairMask, Shift: LongWord;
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
      Shift := Index * 2;
      PairMask := LongWord(3) shl Shift;
      if not ModeLast then SetField(Address, PairMask, Mode shl Shift);
      if Mode = 1 then begin
        SetField(Address + 8, PairMask, Speed shl Shift);
        SetField(Address + 4, SingleMask, Drive shl Index);
      end;
      SetField(Address + 12, PairMask, Pull shl Shift);
      if ModeLast then SetField(Address, PairMask, Mode shl Shift);
    end;
  end;
end;

procedure GPIO_Digital_Input(Port: Pointer; PinMask: LongWord);
begin
  Configure(Port, PinMask, 0, 0, 0, 0, False);
end;

procedure GPIO_Digital_Output(Port: Pointer; PinMask: LongWord);
begin
  Configure(Port, PinMask, 1, 0, 3, 0, False);
end;

procedure GPIO_Config(Port: Pointer; PinMask, Options: LongWord);
const
  ModeOptions = _GPIO_CFG_MODE_INPUT or _GPIO_CFG_MODE_OUTPUT;
  DriveOptions = _GPIO_CFG_OTYPE_PP or _GPIO_CFG_OTYPE_OD;
  PullOptions = _GPIO_CFG_PULL_NO or _GPIO_CFG_PULL_UP or _GPIO_CFG_PULL_DOWN;
  SpeedOptions = _GPIO_CFG_SPEED_MEDIUM or _GPIO_CFG_SPEED_FAST or _GPIO_CFG_SPEED_HIGH or _GPIO_CFG_SPEED_MAX;
var Mode, Drive, Speed, Pull: LongWord;
begin
  if Options and not LongWord(ModeOptions or DriveOptions or PullOptions or SpeedOptions) <> 0 then Halt(205);
  case Options and PullOptions of
    0, _GPIO_CFG_PULL_NO: Pull := 0;
    _GPIO_CFG_PULL_UP: Pull := 1;
    _GPIO_CFG_PULL_DOWN: Pull := 2;
  else
    Halt(205);
  end;
  case Options and ModeOptions of
    _GPIO_CFG_MODE_INPUT: begin
      if Options and (DriveOptions or SpeedOptions) <> 0 then Halt(205);
      Mode := 0;
      Drive := 0;
      Speed := 0;
    end;
    _GPIO_CFG_MODE_OUTPUT: begin
      Mode := 1;
      case Options and DriveOptions of
        _GPIO_CFG_OTYPE_PP: Drive := 0;
        _GPIO_CFG_OTYPE_OD: Drive := 1;
      else
        Halt(205);
      end;
      case Options and SpeedOptions of
        _GPIO_CFG_SPEED_LOW: Speed := 0;
        _GPIO_CFG_SPEED_MEDIUM: Speed := 1;
        _GPIO_CFG_SPEED_FAST: Speed := 2;
        _GPIO_CFG_SPEED_HIGH, _GPIO_CFG_SPEED_MAX: Speed := 3;
      else
        Halt(205);
      end;
    end;
  else
    Halt(205);
  end;
  Configure(Port, PinMask, Mode, Drive, Speed, Pull, True);
end;

end.
