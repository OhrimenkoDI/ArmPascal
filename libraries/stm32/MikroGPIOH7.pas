unit MikroGPIOH7;
{$mode objfpc}{$H-}{$R-}{$Q-}
interface
{$if not (defined(FPC_MCU_STM32H743VI) or defined(FPC_MCU_STM32H723ZG))}
{$fatal MikroGPIOH7 requires STM32H743VI or STM32H723ZG}
{$endif}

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
  GPIOA_BASE: LongWord absolute $58020000;
  GPIOB_BASE: LongWord absolute $58020400;
  GPIOC_BASE: LongWord absolute $58020800;
  GPIOD_BASE: LongWord absolute $58020C00;
  GPIOE_BASE: LongWord absolute $58021000;
  GPIOF_BASE: LongWord absolute $58021400;
  GPIOG_BASE: LongWord absolute $58021800;
  GPIOH_BASE: LongWord absolute $58021C00;
{$ifdef FPC_MCU_STM32H743VI}
  GPIOI_BASE: LongWord absolute $58022000;
{$endif}
  GPIOJ_BASE: LongWord absolute $58022400;
  GPIOK_BASE: LongWord absolute $58022800;

procedure GPIO_Digital_Input(Port: Pointer; PinMask: LongWord);
procedure GPIO_Digital_Output(Port: Pointer; PinMask: LongWord);

implementation

uses MikroCompat;

const
  GPIOFirst = $58020000;
  GPIOLast = $58022800;
  RCCAHB4ENR = $580244E0;

procedure SetField(Address, ClearMask, SetMask: LongWord);
var RegisterWord: PLongWord;
    Previous: LongWord;
begin
  RegisterWord := PLongWord(Address);
  Previous := __APCVolatileLoad32(RegisterWord);
  __APCVolatileStore32(RegisterWord, (Previous and not ClearMask) or SetMask);
end;

procedure ConfigureDigital(Port: Pointer; PinMask: LongWord; IsOutput: Boolean);
var Address, ClockMask, Index, PairMask, OutputMode: LongWord;
begin
  Address := LongWord(Port);
  if (Address < GPIOFirst) or (Address > GPIOLast) or (Address and $3FF <> 0) or
     (PinMask > $FFFF) then Halt(205);
  {$ifdef FPC_MCU_STM32H723ZG}
  if Address = $58022000 then Halt(205);
  {$endif}
  if PinMask = 0 then Exit;
  ClockMask := LongWord(1) shl ((Address - GPIOFirst) shr 10);
  SetField(RCCAHB4ENR, 0, ClockMask);
  __APCVolatileLoad32(PLongWord(RCCAHB4ENR));

  PairMask := 0;
  OutputMode := 0;
  for Index := 0 to 15 do
    if PinMask and (LongWord(1) shl Index) <> 0 then begin
      PairMask := PairMask or (LongWord(3) shl (Index * 2));
      OutputMode := OutputMode or (LongWord(1) shl (Index * 2));
    end;

  if IsOutput then begin
    SetField(Address + 4, PinMask, 0);
    SetField(Address + 8, PairMask, PairMask);
  end else
    OutputMode := 0;
  SetField(Address + 12, PairMask, 0);
  SetField(Address, PairMask, OutputMode);
end;

procedure GPIO_Digital_Input(Port: Pointer; PinMask: LongWord);
begin
  ConfigureDigital(Port, PinMask, False);
end;

procedure GPIO_Digital_Output(Port: Pointer; PinMask: LongWord);
begin
  ConfigureDigital(Port, PinMask, True);
end;

end.
