unit MikroUART1F401;
{$mode objfpc}{$H-}{$B-}{$J-}
{$if not (defined(FPC_MCU_STM32F401CC) or defined(FPC_MCU_STM32F401RC) or defined(FPC_MCU_STM32F401RE))}
  {$fatal MikroUART1F401 requires an STM32F401CC/RC/RE target}
{$endif}

interface

type
  TArmMikroUART1Pins = record
    Port, Pins, PairMask, AlternateMask, AlternateValue: LongWord;
  end;

const
  _UART_8_BIT_DATA = 0;
  _UART_NOPARITY = 0;
  _UART_ONE_STOPBIT = 0;
  _GPIO_MODULE_UART1_PB67: TArmMikroUART1Pins =
    (Port: $40020400; Pins: $C0; PairMask: $F000; AlternateMask: $FF000000; AlternateValue: $77000000);

procedure UART1_Init_Advanced(BaudRate: LongWord; DataBits, Parity, StopBits: Word; Module: Pointer);

implementation

uses MikroClockF401;

var
  GpioBClock: LongWord absolute $42470604; { RCC_AHB1ENR bit 1. }
  Uart1Clock: LongWord absolute $42470890; { RCC_APB2ENR bit 4. }
  GpioBMode: LongWord absolute $40020400;
  GpioBOutputType: LongWord absolute $40020404;
  GpioBOutputSpeed: LongWord absolute $40020408;
  GpioBPull: LongWord absolute $4002040C;
  GpioBAlternateLow: LongWord absolute $40020420;
  UartBrr: LongWord absolute $40011008;
  UartCr1: LongWord absolute $4001100C;
  UartCr2: LongWord absolute $40011010;
  UartCr3: LongWord absolute $40011014;

procedure CompleteClockEnable; assembler; nostackframe;
asm
  dsb
end;

procedure UART1_Init_Advanced(BaudRate: LongWord; DataBits, Parity, StopBits: Word; Module: Pointer);
var AhbClock, BusClock, Divider: LongWord;
begin
  if (DataBits <> _UART_8_BIT_DATA) or (Parity <> _UART_NOPARITY) or (StopBits <> _UART_ONE_STOPBIT)
     or (Module <> @_GPIO_MODULE_UART1_PB67) or (BaudRate = 0) then Halt(210);
  APCReadF401Clock(AhbClock, BusClock);
  if BaudRate > BusClock div 16 then Halt(210);
  Divider := (BusClock + BaudRate div 2) div BaudRate;
  if Divider > $FFFF then Halt(210);

  GpioBClock := 1;
  Uart1Clock := 1;
  CompleteClockEnable;
  if UartCr1 and $2000 <> 0 then Halt(210); { Requires an inactive UART. }

  GpioBOutputType := GpioBOutputType and not _GPIO_MODULE_UART1_PB67.Pins;
  GpioBOutputSpeed := (GpioBOutputSpeed and not _GPIO_MODULE_UART1_PB67.PairMask) or $A000;
  GpioBPull := GpioBPull and not _GPIO_MODULE_UART1_PB67.PairMask;
  GpioBAlternateLow := (GpioBAlternateLow and not _GPIO_MODULE_UART1_PB67.AlternateMask)
                       or _GPIO_MODULE_UART1_PB67.AlternateValue;
  GpioBMode := (GpioBMode and not _GPIO_MODULE_UART1_PB67.PairMask) or $A000;

  UartCr1 := 0;
  UartCr2 := 0;
  UartCr3 := 0;
  UartBrr := Divider;
  UartCr1 := $200C; { UE | TE | RE, oversample by 16. }
end;

end.
