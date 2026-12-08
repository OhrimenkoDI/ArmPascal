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

const
  RccCfg = $40023808;
  RccPll = $40023804;
  GpioBClock = $42470604; { RCC_AHB1ENR bit 1. }
  Uart1Clock = $42470890; { RCC_APB2ENR bit 4. }
  UartBrr = $40011008;
  UartCr1 = $4001100C;
  UartCr2 = $40011010;
  UartCr3 = $40011014;
  HsiHz = 16000000;
  AhbShift: array[0..15] of Byte = (0,0,0,0,0,0,0,0,1,2,3,4,6,7,8,9);
  ApbShift: array[0..7] of Byte = (0,0,0,0,1,2,3,4);

function LoadRegister(Address: LongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

procedure StoreRegister(Address, Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

procedure CompleteClockEnable; assembler; nostackframe;
asm
  dsb
end;

procedure UpdateField(Address, Mask, Value: LongWord);
begin
  StoreRegister(Address, (LoadRegister(Address) and not Mask) or Value);
end;

function Apb2Frequency: LongWord;
var Config, Pll, M, N, P, SysClock: LongWord;
    VcoNumerator: QWord;
begin
  Config := LoadRegister(RccCfg);
  case (Config shr 2) and 3 of { SWS: active source. }
    0: SysClock := HsiHz;
    2: begin
      Pll := LoadRegister(RccPll);
      M := Pll and $3F;
      N := (Pll shr 6) and $1FF;
      P := 2 * (((Pll shr 16) and 3)+1);
      { Only the internal 16 MHz source has a known frequency here. }
      if (Pll and $00400000 <> 0) or (M < 8) or (M > 16) or (N < 50) or (N > 432) then Halt(210);
      VcoNumerator := QWord(HsiHz) * N;
      if (VcoNumerator < QWord(100000000) * M) or (VcoNumerator > QWord(432000000) * M) then Halt(210);
      SysClock := VcoNumerator div (M * P);
      if SysClock > 84000000 then Halt(210);
    end;
  else
    Halt(210);
  end;
  Result := SysClock shr (AhbShift[(Config shr 4) and $F] + ApbShift[(Config shr 13) and 7]);
end;

procedure UART1_Init_Advanced(BaudRate: LongWord; DataBits, Parity, StopBits: Word; Module: Pointer);
var BusClock, Divider: LongWord;
    Pins: TArmMikroUART1Pins;
begin
  if (DataBits <> _UART_8_BIT_DATA) or (Parity <> _UART_NOPARITY) or (StopBits <> _UART_ONE_STOPBIT)
     or (Module <> @_GPIO_MODULE_UART1_PB67) or (BaudRate = 0) then Halt(210);
  BusClock := Apb2Frequency;
  if BaudRate > BusClock div 16 then Halt(210);
  Divider := (BusClock + BaudRate div 2) div BaudRate;
  if Divider > $FFFF then Halt(210);

  StoreRegister(GpioBClock, 1);
  StoreRegister(Uart1Clock, 1);
  CompleteClockEnable;
  if LoadRegister(UartCr1) and $2000 <> 0 then Halt(210); { Requires an inactive UART. }

  Pins := _GPIO_MODULE_UART1_PB67;
  UpdateField(Pins.Port+$04, Pins.Pins, 0); { Push-pull. }
  UpdateField(Pins.Port+$08, Pins.PairMask, $A000); { High speed on both pins. }
  UpdateField(Pins.Port+$0C, Pins.PairMask, 0); { Floating inputs. }
  UpdateField(Pins.Port+$20, Pins.AlternateMask, Pins.AlternateValue);
  UpdateField(Pins.Port, Pins.PairMask, $A000); { Alternate-function mode. }

  StoreRegister(UartCr1, 0);
  StoreRegister(UartCr2, 0);
  StoreRegister(UartCr3, 0);
  StoreRegister(UartBrr, Divider);
  StoreRegister(UartCr1, $200C); { UE | TE | RE, oversample by 16. }
end;

end.
