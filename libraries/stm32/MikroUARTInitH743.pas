unit MikroUARTInitH743;
{$mode objfpc}{$H-}{$B-}{$J-}
{$if not defined(FPC_MCU_STM32H743VI)}
  {$fatal MikroUARTInitH743 requires STM32H743VI}
{$endif}

interface

type
  Module_Struct = record
    Pins, Configs: array[0..12] of LongWord;
    GPIO_Remap: LongWord;
  end;

const
  _UART_8_BIT_DATA = 0;
  _UART_NOPARITY = 0;
  _UART_ONE_STOPBIT = 0;
  _GPIO_MODULE_UART1_PA9_10: Module_Struct =
    (Pins: ($709,$70A,$FFFFFFFF,0,0,0,0,0,0,0,0,0,0);
     Configs: (0,0,0,0,0,0,0,0,0,0,0,0,0); GPIO_Remap: 0);
  _GPIO_MODULE_UART2_PA23: Module_Struct =
    (Pins: ($702,$703,$FFFFFFFF,0,0,0,0,0,0,0,0,0,0);
     Configs: (0,0,0,0,0,0,0,0,0,0,0,0,0); GPIO_Remap: 0);
  _GPIO_MODULE_UART3_PD89: Module_Struct =
    (Pins: ($738,$739,$FFFFFFFF,0,0,0,0,0,0,0,0,0,0);
     Configs: (0,0,0,0,0,0,0,0,0,0,0,0,0); GPIO_Remap: 0);
  _GPIO_MODULE_UART4_PA01: Module_Struct =
    (Pins: ($800,$801,$FFFFFFFF,0,0,0,0,0,0,0,0,0,0);
     Configs: (0,0,0,0,0,0,0,0,0,0,0,0,0); GPIO_Remap: 0);
  _GPIO_MODULE_UART6_PC67: Module_Struct =
    (Pins: ($726,$727,$FFFFFFFF,0,0,0,0,0,0,0,0,0,0);
     Configs: (0,0,0,0,0,0,0,0,0,0,0,0,0); GPIO_Remap: 0);
  _GPIO_MODULE_UART7_PE87: Module_Struct =
    (Pins: ($748,$747,$FFFFFFFF,0,0,0,0,0,0,0,0,0,0);
     Configs: (0,0,0,0,0,0,0,0,0,0,0,0,0); GPIO_Remap: 0);

procedure UART1_Init_Advanced(BaudRate: LongWord; DataBits, Parity, StopBits: Word; Module: Pointer);
procedure UART2_Init_Advanced(BaudRate: LongWord; DataBits, Parity, StopBits: Word; Module: Pointer);
procedure UART3_Init_Advanced(BaudRate: LongWord; DataBits, Parity, StopBits: Word; Module: Pointer);
procedure UART4_Init_Advanced(BaudRate: LongWord; DataBits, Parity, StopBits: Word; Module: Pointer);
procedure UART6_Init_Advanced(BaudRate: LongWord; DataBits, Parity, StopBits: Word; Module: Pointer);
procedure UART7_Init_Advanced(BaudRate: LongWord; DataBits, Parity, StopBits: Word; Module: Pointer);

implementation

uses MikroClockTreeH7, MikroCompat;

type
  PModule = ^Module_Struct;
  TUartRoute = record
    Registers: LongWord;
    PortIndex, TxPin, RxPin, Alternate, ClockBit: Byte;
    OnApb2: Boolean;
  end;

const
  HseHz = 25000000;
  RCC_D2CCIP2R = $58024454;
  RCC_AHB4ENR = $580244E0;
  RCC_APB1LENR = $580244E8;
  RCC_APB2ENR = $580244F0;
  Routes: array[0..5] of TUartRoute = (
    (Registers: $40011000; PortIndex: 0; TxPin: 9; RxPin: 10;
     Alternate: 7; ClockBit: 4; OnApb2: True),
    (Registers: $40004400; PortIndex: 0; TxPin: 2; RxPin: 3;
     Alternate: 7; ClockBit: 17; OnApb2: False),
    (Registers: $40004800; PortIndex: 3; TxPin: 8; RxPin: 9;
     Alternate: 7; ClockBit: 18; OnApb2: False),
    (Registers: $40004C00; PortIndex: 0; TxPin: 0; RxPin: 1;
     Alternate: 8; ClockBit: 19; OnApb2: False),
    (Registers: $40011400; PortIndex: 2; TxPin: 6; RxPin: 7;
     Alternate: 7; ClockBit: 5; OnApb2: True),
    (Registers: $40007800; PortIndex: 4; TxPin: 8; RxPin: 7;
     Alternate: 7; ClockBit: 30; OnApb2: False)
  );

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

procedure RoutePin(Port: LongWord; Pin, Alternate: Byte);
var PairShift, AlternateShift, AlternateRegister: LongWord;
begin
  PairShift := 2*Pin;
  AlternateShift := 4*(Pin and 7);
  AlternateRegister := Port+$20+4*(Pin shr 3);
  ChangeField(Port+$04, LongWord(1) shl Pin, 0);
  ChangeField(Port+$08, LongWord(3) shl PairShift, LongWord(3) shl PairShift);
  ChangeField(Port+$0C, LongWord(3) shl PairShift, 0);
  ChangeField(AlternateRegister, LongWord($F) shl AlternateShift, LongWord(Alternate) shl AlternateShift);
  ChangeField(Port, LongWord(3) shl PairShift, LongWord(2) shl PairShift);
end;

procedure InitUart(const Route: TUartRoute; BaudRate: LongWord; DataBits, Parity, StopBits: Word;
                   Module: Pointer);
var Tree: TH7ClockTree;
    PinPrefix, ClockHz, ClockRegister, KernelMask, Divider, Port, Base: LongWord;
begin
  if (BaudRate=0) or (Module=nil) or (DataBits<>_UART_8_BIT_DATA)
      or (Parity<>_UART_NOPARITY) or (StopBits<>_UART_ONE_STOPBIT) then Halt(210);
  PinPrefix := (LongWord(Route.Alternate) shl 8) or (LongWord(Route.PortIndex) shl 4);
  if (PModule(Module)^.Pins[0]<>(PinPrefix or Route.TxPin))
      or (PModule(Module)^.Pins[1]<>(PinPrefix or Route.RxPin))
      or (PModule(Module)^.Pins[2]<>$FFFFFFFF) then Halt(210);

  if not APCReadH7Clocks(HseHz,Tree) then Halt(210);
  if Route.OnApb2 then begin
    ClockHz := Tree.Apb2Hz;
    ClockRegister := RCC_APB2ENR;
    KernelMask := $38;
  end else begin
    ClockHz := Tree.Apb1Hz;
    ClockRegister := RCC_APB1LENR;
    KernelMask := $07;
  end;
  if (__APCVolatileLoad32(PLongWord(RCC_D2CCIP2R)) and KernelMask<>0)
      or (BaudRate>ClockHz div 16) then Halt(210);
  Divider := (ClockHz+BaudRate div 2) div BaudRate;
  if (Divider<16) or (Divider>$FFFF) then Halt(210);

  EnableClock(RCC_AHB4ENR,LongWord(1) shl Route.PortIndex);
  EnableClock(ClockRegister,LongWord(1) shl Route.ClockBit);
  Base := Route.Registers;
  if __APCVolatileLoad32(PLongWord(Base)) and 1<>0 then Halt(210);

  Port := $58020000+LongWord(Route.PortIndex)*$400;
  RoutePin(Port,Route.TxPin,Route.Alternate);
  RoutePin(Port,Route.RxPin,Route.Alternate);
  __APCVolatileStore32(PLongWord(Base+$00),0);
  __APCVolatileStore32(PLongWord(Base+$04),0);
  __APCVolatileStore32(PLongWord(Base+$08),0);
  __APCVolatileStore32(PLongWord(Base+$2C),0);
  __APCVolatileStore32(PLongWord(Base+$0C),Divider);
  __APCVolatileStore32(PLongWord(Base+$00),$0D); { UE | TE | RE, oversample by 16. }
end;

procedure UART1_Init_Advanced(BaudRate: LongWord; DataBits, Parity, StopBits: Word; Module: Pointer);
begin
  InitUart(Routes[0], BaudRate, DataBits, Parity, StopBits, Module);
end;

procedure UART2_Init_Advanced(BaudRate: LongWord; DataBits, Parity, StopBits: Word; Module: Pointer);
begin
  InitUart(Routes[1], BaudRate, DataBits, Parity, StopBits, Module);
end;

procedure UART3_Init_Advanced(BaudRate: LongWord; DataBits, Parity, StopBits: Word; Module: Pointer);
begin
  InitUart(Routes[2], BaudRate, DataBits, Parity, StopBits, Module);
end;

procedure UART4_Init_Advanced(BaudRate: LongWord; DataBits, Parity, StopBits: Word; Module: Pointer);
begin
  InitUart(Routes[3], BaudRate, DataBits, Parity, StopBits, Module);
end;

procedure UART6_Init_Advanced(BaudRate: LongWord; DataBits, Parity, StopBits: Word; Module: Pointer);
begin
  InitUart(Routes[4], BaudRate, DataBits, Parity, StopBits, Module);
end;

procedure UART7_Init_Advanced(BaudRate: LongWord; DataBits, Parity, StopBits: Word; Module: Pointer);
begin
  InitUart(Routes[5], BaudRate, DataBits, Parity, StopBits, Module);
end;

end.
