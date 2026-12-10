unit MikroSPI1H743;
{$mode objfpc}{$H-}{$B-}{$J-}
{$if not defined(FPC_MCU_STM32H743VI)}
  {$fatal MikroSPI1H743 requires STM32H743VI}
{$endif}

interface

const
  __SPI_CONFIG = $1018;
  _SPI_FPCLK_DIV32 = 4;
  _SPI_MASTER = $00400000;
  _SPI_8_BIT = $00000007;
  _SPI_CLK_IDLE_LOW = 0;
  _SPI_FIRST_CLK_EDGE_TRANSITION = 0;
  _SPI_MSB_FIRST = 0;
  _SPI_SS_DISABLE = 0;
  _SPI_SSM_ENABLE = $04000000;
  _SPI_SSI_1 = $00001000;

var
  SPI1_CR1: LongWord absolute $40013000;
  SPI1_CR2: LongWord absolute $40013004;
  SPI1_CFG1: LongWord absolute $40013008;
  SPI1_CFG2: LongWord absolute $4001300C;
  SPI1_IER: LongWord absolute $40013010;
  SPI1_SR: LongWord absolute $40013014;
  SPI1_IFCR: LongWord absolute $40013018;

procedure SPI1_Init_Advanced(Prescaler, Settings: LongWord; Module: Pointer);

implementation

uses MikroCompat, MikroClockRegistersH7;

type
  PPinList = ^TPinList;
  TPinList = array[0..3] of LongWord;

procedure ChangeField(Address, ClearMask, SetMask: LongWord);
var RegisterWord: PLongWord;
begin
  RegisterWord := PLongWord(Address);
  __APCVolatileStore32(RegisterWord, (__APCVolatileLoad32(RegisterWord) and not ClearMask) or SetMask);
end;

procedure SetAlternate5(Port: LongWord; Pin: Byte);
var PairShift, AlternateShift: LongWord;
begin
  PairShift := 2*Pin;
  AlternateShift := 4*Pin;
  ChangeField(Port+$04, LongWord(1) shl Pin, 0);
  ChangeField(Port+$08, LongWord(3) shl PairShift, LongWord(3) shl PairShift);
  ChangeField(Port+$0C, LongWord(3) shl PairShift, 0);
  ChangeField(Port+$20, LongWord($F) shl AlternateShift, LongWord(5) shl AlternateShift);
  ChangeField(Port, LongWord(3) shl PairShift, LongWord(2) shl PairShift);
end;

procedure SPI1_Init_Advanced(Prescaler, Settings: LongWord; Module: Pointer);
const
  SupportedSettings = _SPI_MASTER or _SPI_8_BIT or _SPI_SSM_ENABLE or _SPI_SSI_1;
  GpioB = $58020400;
  GpioD = $58020C00;
begin
  if (Prescaler<>_SPI_FPCLK_DIV32) or (Settings<>SupportedSettings) or (Module=nil) then Halt(214);
  if (PPinList(Module)^[0]<>$513) or (PPinList(Module)^[1]<>$514)
      or (PPinList(Module)^[2]<>$537) or (PPinList(Module)^[3]<>$FFFFFFFF) then Halt(214);

  ChangeField($580244E0, 0, (1 shl 1) or (1 shl 3));
  __APCVolatileLoad32(@RCC_AHB4ENR);
  ChangeField($580244F0, 0, 1 shl 12);
  __APCVolatileLoad32(@RCC_APB2ENR);
  if __APCVolatileLoad32(@SPI1_CR1) and 1<>0 then Halt(214);
  SetAlternate5(GpioB,3);
  SetAlternate5(GpioB,4);
  SetAlternate5(GpioD,7);

  __APCVolatileStore32(@SPI1_CR2,0);
  __APCVolatileStore32(@SPI1_CFG1,(Prescaler shl 28) or _SPI_8_BIT);
  __APCVolatileStore32(@SPI1_CFG2,_SPI_MASTER or _SPI_SSM_ENABLE);
  __APCVolatileStore32(@SPI1_IER,0);
  __APCVolatileStore32(@SPI1_CR1,_SPI_SSI_1);
end;

end.
