unit MikroUARTF767;
{$mode objfpc}{$H-}{$B-}
{$if not defined(FPC_MCU_STM32F767ZI)}
  {$fatal MikroUARTF767 requires STM32F767ZI}
{$endif}

interface

type
  TUartPins = record
    TxPort, RxPort: LongWord;
    TxPin, RxPin, Alternate: Byte;
  end;

const
  _UART_8_BIT_DATA = 0;
  _UART_9_BIT_DATA = $1000;
  _UART_NOPARITY = 0;
  _UART_ONE_STOPBIT = 0;
  _GPIO_MODULE_UART2_PD56: TUartPins =
    (TxPort:$40020C00; RxPort:$40020C00; TxPin:5; RxPin:6; Alternate:7);
  _GPIO_MODULE_UART5_PC12_PD2: TUartPins =
    (TxPort:$40020800; RxPort:$40020C00; TxPin:12; RxPin:2; Alternate:8);

procedure UART2_Init_Advanced(BaudRate: LongWord; DataBits, Parity, StopBits: Word; Module: Pointer);
procedure UART5_Init_Advanced(BaudRate: LongWord; DataBits, Parity, StopBits: Word; Module: Pointer);

implementation

uses MikroDelayF767;

const
  RccAhb1Enr = $40023830;
  RccApb1Enr = $40023840;
  RccDckCfgr2 = $40023890;
  GpioA = $40020000;
  Uart2 = $40004400;
  Uart5 = $40005000;
  UartEnableTxRx = $D;
  ParityEnable = $400;
  ParityOdd = $200;

function LoadRegister(Address: LongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

procedure StoreRegister(Address, Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

procedure UpdateRegister(Address, Mask, Value: LongWord);
var Previous: LongWord;
begin
  Previous := LoadRegister(Address);
  StoreRegister(Address, (Previous and not Mask) or Value);
end;

procedure ConfigurePin(Port: LongWord; Pin, Alternate: Byte);
var PairShift, AfShift, PinMask, PairMask, ClockBit: LongWord;
begin
  ClockBit := LongWord(1) shl ((Port - GpioA) shr 10);
  UpdateRegister(RccAhb1Enr, 0, ClockBit);
  LoadRegister(RccAhb1Enr);
  PinMask := LongWord(1) shl Pin;
  PairShift := Pin * 2;
  PairMask := LongWord(3) shl PairShift;
  AfShift := (Pin and 7) * 4;
  UpdateRegister(Port + 4, PinMask, 0);
  UpdateRegister(Port + 8, PairMask, PairMask);
  UpdateRegister(Port + 12, PairMask, 0);
  UpdateRegister(Port + $20 + (Pin shr 3) * 4, LongWord($F) shl AfShift,
                 LongWord(Alternate) shl AfShift);
  UpdateRegister(Port, PairMask, LongWord(2) shl PairShift);
end;

procedure InitializeUart(Base, ClockMask, ClockSelectMask, BaudRate: LongWord;
                         DataBits, Parity, StopBits: Word; const Pins: TUartPins);
var AhbClock, Apb1Clock, Apb2Clock, Divider, Frame: LongWord;
begin
  if (BaudRate = 0) or (StopBits <> _UART_ONE_STOPBIT) or
     ((DataBits <> _UART_8_BIT_DATA) and (DataBits <> _UART_9_BIT_DATA)) or
     ((Parity <> 0) and (Parity <> ParityEnable) and (Parity <> (ParityEnable or ParityOdd)))
     then Halt(214);
  APCReadF767Clock(AhbClock, Apb1Clock, Apb2Clock);
  { This initializer uses the APB1 kernel clock and oversampling by 16. }
  if (BaudRate > Apb1Clock div 16) or (LoadRegister(RccDckCfgr2) and ClockSelectMask <> 0)
     then Halt(214);
  Divider := (Apb1Clock + BaudRate div 2) div BaudRate;
  if Divider > $FFFF then Halt(214);
  Frame := LongWord(DataBits) or Parity;
  ConfigurePin(Pins.TxPort, Pins.TxPin, Pins.Alternate);
  ConfigurePin(Pins.RxPort, Pins.RxPin, Pins.Alternate);
  UpdateRegister(RccApb1Enr, 0, ClockMask);
  LoadRegister(RccApb1Enr);
  UpdateRegister(Base, 1, 0);
  StoreRegister(Base + 4, StopBits);
  StoreRegister(Base + 8, 0);
  StoreRegister(Base + 12, Divider);
  StoreRegister(Base, Frame or UartEnableTxRx);
end;

procedure UART2_Init_Advanced(BaudRate: LongWord; DataBits, Parity, StopBits: Word; Module: Pointer);
begin
  if Module <> @_GPIO_MODULE_UART2_PD56 then Halt(214);
  InitializeUart(Uart2, 1 shl 17, 3 shl 2, BaudRate, DataBits, Parity, StopBits,
                 _GPIO_MODULE_UART2_PD56);
end;

procedure UART5_Init_Advanced(BaudRate: LongWord; DataBits, Parity, StopBits: Word; Module: Pointer);
begin
  if Module <> @_GPIO_MODULE_UART5_PC12_PD2 then Halt(214);
  InitializeUart(Uart5, 1 shl 20, 3 shl 8, BaudRate, DataBits, Parity, StopBits,
                 _GPIO_MODULE_UART5_PC12_PD2);
end;

end.
