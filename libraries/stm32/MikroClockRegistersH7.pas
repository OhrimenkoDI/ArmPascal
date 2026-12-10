unit MikroClockRegistersH7;
{$mode objfpc}{$H-}
{$if not (defined(FPC_MCU_STM32H743VI) or defined(FPC_MCU_STM32H723ZG))}
  {$fatal MikroClockRegistersH7 requires STM32H743VI or STM32H723ZG}
{$endif}

interface

{ Word-sized volatile MMIO. Addresses are common to RM0433 and RM0468. }
var
  PWR_CR3: System.LongWord absolute $5802480C;

  RCC_CR: System.LongWord absolute $58024400;
  RCC_CFGR: System.LongWord absolute $58024410;
  RCC_D1CFGR: System.LongWord absolute $58024418;
  RCC_D2CFGR: System.LongWord absolute $5802441C;
  RCC_D3CFGR: System.LongWord absolute $58024420;
  RCC_PLLCKSELR: System.LongWord absolute $58024428;
  RCC_PLLCFGR: System.LongWord absolute $5802442C;
  RCC_PLL1DIVR: System.LongWord absolute $58024430;
  RCC_PLL2DIVR: System.LongWord absolute $58024438;
  RCC_PLL2FRACR: System.LongWord absolute $5802443C;
  RCC_PLL3DIVR: System.LongWord absolute $58024440;
  RCC_PLL3FRACR: System.LongWord absolute $58024444;
  RCC_D1CCIPR: System.LongWord absolute $5802444C;
  RCC_D2CCIP1R: System.LongWord absolute $58024450;
  RCC_D2CCIP2R: System.LongWord absolute $58024454;
  RCC_AHB3RSTR: System.LongWord absolute $5802447C;
  RCC_APB1LRSTR: System.LongWord absolute $58024490;
  RCC_APB2RSTR: System.LongWord absolute $58024498;
  RCC_AHB3ENR: System.LongWord absolute $580244D4;
  RCC_AHB1ENR: System.LongWord absolute $580244D8;
  RCC_AHB2ENR: System.LongWord absolute $580244DC;
  RCC_AHB4ENR: System.LongWord absolute $580244E0;
  RCC_APB1LENR: System.LongWord absolute $580244E8;
  RCC_APB2ENR: System.LongWord absolute $580244F0;
  RCC_APB4ENR: System.LongWord absolute $580244F4;

  GPIOA_MODER: System.LongWord absolute $58020000;
  GPIOA_OTYPER: System.LongWord absolute $58020004;
  GPIOA_OSPEEDR: System.LongWord absolute $58020008;
  GPIOA_PUPDR: System.LongWord absolute $5802000C;
  GPIOA_IDR: System.LongWord absolute $58020010;
  GPIOA_AFRL: System.LongWord absolute $58020020;
  GPIOA_AFRH: System.LongWord absolute $58020024;

  GPIOB_MODER: System.LongWord absolute $58020400;
  GPIOB_OTYPER: System.LongWord absolute $58020404;
  GPIOB_OSPEEDR: System.LongWord absolute $58020408;
  GPIOB_PUPDR: System.LongWord absolute $5802040C;
  GPIOB_AFRL: System.LongWord absolute $58020420;

  GPIOC_MODER: System.LongWord absolute $58020800;
  GPIOC_OTYPER: System.LongWord absolute $58020804;
  GPIOC_OSPEEDR: System.LongWord absolute $58020808;
  GPIOC_PUPDR: System.LongWord absolute $5802080C;
  GPIOC_AFRL: System.LongWord absolute $58020820;
  GPIOC_AFRH: System.LongWord absolute $58020824;

  GPIOD_MODER: System.LongWord absolute $58020C00;
  GPIOD_OTYPER: System.LongWord absolute $58020C04;
  GPIOD_OSPEEDR: System.LongWord absolute $58020C08;
  GPIOD_PUPDR: System.LongWord absolute $58020C0C;
  GPIOD_BSRR: System.LongWord absolute $58020C18;
  GPIOD_AFRL: System.LongWord absolute $58020C20;

  GPIOE_MODER: System.LongWord absolute $58021000;
  GPIOE_OTYPER: System.LongWord absolute $58021004;
  GPIOE_OSPEEDR: System.LongWord absolute $58021008;
  GPIOE_PUPDR: System.LongWord absolute $5802100C;
  GPIOE_IDR: System.LongWord absolute $58021010;
  GPIOE_AFRL: System.LongWord absolute $58021020;
  GPIOE_AFRH: System.LongWord absolute $58021024;

function APCH7ReadDMAClock(Controller: System.LongWord): System.LongWord;
procedure APCH7WriteDMAClock(Controller, Enabled: System.LongWord);

implementation

function APCH7ReadDMAClock(Controller: System.LongWord): System.LongWord;
begin
  if (Controller < 1) or (Controller > 2) then Halt(203);
  Result := (RCC_AHB1ENR shr (Controller-1)) and 1;
end;

procedure APCH7WriteDMAClock(Controller, Enabled: System.LongWord);
var Shift, Mask: System.LongWord;
begin
  if (Controller < 1) or (Controller > 2) or (Enabled > 1) then Halt(203);
  Shift := Controller-1;
  Mask := System.LongWord(1) shl Shift;
  RCC_AHB1ENR := (RCC_AHB1ENR and not (Mask or $1C)) or (Enabled shl Shift);
end;

end.
