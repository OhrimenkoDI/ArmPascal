unit MikroGPIOF767;
{$mode objfpc}{$H-}{$R-}{$Q-}
interface
{$ifndef FPC_MCU_STM32F767ZI}
{$fatal MikroGPIOF767 requires STM32F767ZI}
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
  GPIOA_BASE: LongWord absolute $40020000;
  GPIOB_BASE: LongWord absolute $40020400;
  GPIOC_BASE: LongWord absolute $40020800;
  GPIOD_BASE: LongWord absolute $40020C00;
  GPIOE_BASE: LongWord absolute $40021000;
  GPIOF_BASE: LongWord absolute $40021400;
  GPIOG_BASE: LongWord absolute $40021800;
  GPIOC_ODR: LongWord absolute $40020814;

procedure GPIO_Digital_Input(Port: Pointer; PinMask: LongWord);
procedure GPIO_Digital_Output(Port: Pointer; PinMask: LongWord);

implementation

const
  GPIOFirst = $40020000;
  GPIOLast = $40021800;
  RCCAHB1ENR = $40023830;
  GPIOOutputDataOffset = $14;

function LoadRegister(Address: LongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

procedure StoreRegister(Address, Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

procedure SetField(Address, ClearMask, SetMask: LongWord);
var Previous: LongWord;
begin
  Previous := LoadRegister(Address);
  StoreRegister(Address, (Previous and not ClearMask) or SetMask);
end;

procedure ConfigureDigital(Port: Pointer; PinMask: LongWord; IsOutput: Boolean);
var Address, ClockMask, Index, PinBit, PairShift, PairMask: LongWord;
begin
  Address := LongWord(Port);
  { Legacy UART code passes @GPIOC_ODR in place of its port base. }
  if Address and $3FF = GPIOOutputDataOffset then
    Address := Address - GPIOOutputDataOffset;
  if (Address < GPIOFirst) or (Address > GPIOLast) or (Address and $3FF <> 0) or
     (PinMask > $FFFF) then Halt(205);
  ClockMask := LongWord(1) shl ((Address - GPIOFirst) shr 10);
  SetField(RCCAHB1ENR, 0, ClockMask);
  LoadRegister(RCCAHB1ENR);
  for Index := 0 to 15 do begin
    PinBit := LongWord(1) shl Index;
    if PinMask and PinBit <> 0 then begin
      PairShift := Index * 2;
      PairMask := LongWord(3) shl PairShift;
      SetField(Address, PairMask, LongWord(Ord(IsOutput)) shl PairShift);
      if IsOutput then begin
        SetField(Address + 8, PairMask, PairMask);
        SetField(Address + 4, PinBit, 0);
      end;
      SetField(Address + 12, PairMask, 0);
    end;
  end;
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
