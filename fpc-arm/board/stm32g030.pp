unit STM32G030;
{$mode objfpc}{$H-}
interface

const
  RCC_IOPENR = $40021034;
  GPIOA_MODER = $50000000;
  GPIOA_OTYPER = $50000004;
  GPIOA_BSRR = $50000018;

function Read32(Address: PtrUInt): LongWord;
procedure Write32(Address: PtrUInt; Value: LongWord);
procedure BoardInit;
function Millis: LongWord;

implementation
{$link startup.o}

var TickMs: LongWord;

function Read32(Address: PtrUInt): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

procedure Write32(Address: PtrUInt; Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

procedure SysTickHandler; public name 'SysTick_Handler';
begin
  Inc(TickMs);
end;

function Millis: LongWord;
begin
  Result := Read32(PtrUInt(@TickMs));
end;

procedure BoardInit;
begin
  { Cold reset clock: HSI16, no PLL, 16 MHz. SWD pins are preserved. }
  Write32(RCC_IOPENR, Read32(RCC_IOPENR) or 1);
  Read32(RCC_IOPENR); { Clock enable read-back. }
  Write32(GPIOA_BSRR, $10);
  Write32(GPIOA_OTYPER, Read32(GPIOA_OTYPER) and not LongWord($10));
  Write32(GPIOA_MODER, (Read32(GPIOA_MODER) and not LongWord($300)) or $100);
  TickMs := 0;
  Write32($E000E010, 0);
  Write32($E000E014, 15999);
  Write32($E000E018, 0);
  Write32($E000E010, 7);
end;

end.
