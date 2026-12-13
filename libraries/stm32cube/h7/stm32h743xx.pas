{ Register subset for STM32H743. See SOURCES.md for upstream provenance. }
unit stm32h743xx;
{$mode objfpc}{$H-}

interface

type
  GPIO_TypeDef = record
    MODER, OTYPER, OSPEEDR, PUPDR, IDR, ODR, BSRR, LCKR: LongWord;
    AFR: array[0..1] of LongWord;
  end;
  PGPIO_TypeDef = ^GPIO_TypeDef;
  RNG_TypeDef = record
    CR, SR, DR: LongWord;
  end;
  PRNG_TypeDef = ^RNG_TypeDef;

const
  GPIOA = PGPIO_TypeDef($58020000);
  GPIOB = PGPIO_TypeDef($58020400);
  GPIOC = PGPIO_TypeDef($58020800);
  GPIOD = PGPIO_TypeDef($58020C00);
  GPIOE = PGPIO_TypeDef($58021000);
  RNG = PRNG_TypeDef($48021800);
  QSPI_BASE = $90000000;
  RCC_BASE = $58024400;
  RCC_CR = RCC_BASE + $00;
  RCC_CFGR = RCC_BASE + $10;
  RCC_D1CFGR = RCC_BASE + $18;
  RCC_D2CFGR = RCC_BASE + $1C;
  RCC_D3CFGR = RCC_BASE + $20;
  RCC_PLLCKSELR = RCC_BASE + $28;
  RCC_PLLCFGR = RCC_BASE + $2C;
  RCC_PLL1DIVR = RCC_BASE + $30;
  RCC_PLL1FRACR = RCC_BASE + $34;
  RCC_D1CCIPR = RCC_BASE + $4C;
  RCC_D2CCIP1R = RCC_BASE + $50;
  RCC_D2CCIP2R = RCC_BASE + $54;
  RCC_BDCR = RCC_BASE + $70;
  RCC_RSR = RCC_BASE + $D0;
  RCC_AHB3ENR = RCC_BASE + $D4;
  RCC_AHB2ENR = RCC_BASE + $DC;
  RCC_AHB4ENR = RCC_BASE + $E0;
  RCC_APB2ENR = RCC_BASE + $F0;
  RCC_APB4ENR = RCC_BASE + $F4;
  PWR_CR1 = $58024800;
  PWR_CSR1 = $58024804;
  PWR_CR3 = $5802480C;
  PWR_CPUCR = $58024810;
  PWR_D3CR = $58024818;
  PWR_WKUPCR = $58024820;
  PWR_WKUPFR = $58024824;
  PWR_WKUPEPR = $58024828;
  EXTI_IMR2 = $58000090;
  FLASH_ACR = $52002000;

function READ_REG(Address: PtrUInt): LongWord; assembler; inline;
procedure WRITE_REG(Address: PtrUInt; Value: LongWord); assembler; inline;
procedure MODIFY_REG(Address: PtrUInt; ClearMask, SetMask: LongWord); inline;

implementation

function READ_REG(Address: PtrUInt): LongWord; assembler; nostackframe; inline;
asm
  ldr r0, [r0]
end;

procedure WRITE_REG(Address: PtrUInt; Value: LongWord); assembler; nostackframe; inline;
asm
  str r1, [r0]
end;

procedure MODIFY_REG(Address: PtrUInt; ClearMask, SetMask: LongWord); inline;
begin
  WRITE_REG(Address, (READ_REG(Address) and not ClearMask) or SetMask);
end;

end.
