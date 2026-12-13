{ CMSIS Cortex-M7 subset based on core_cm7.h.
  Copyright (c) 2009-2019 Arm Limited. SPDX-License-Identifier: Apache-2.0 }
unit core_cm7;
{$mode objfpc}{$H-}

interface

const
  SCB_VTOR = $E000ED08;
  SysTick_CTRL = $E000E010;

procedure __DSB; assembler; inline;
procedure __ISB; assembler; inline;
procedure __DMB; assembler; inline;
procedure __WFI; assembler; inline;
procedure __disable_irq; assembler; inline;
function SysTick_Config(Ticks: LongWord): LongWord;
procedure SCB_EnableICache;
procedure SCB_EnableDCache;
procedure SCB_DisableICache;
procedure SCB_DisableDCache;

implementation

uses stm32h743xx;

const
  SysTick_LOAD = $E000E014;
  SysTick_VAL = $E000E018;
  SCB_CCR = $E000ED14;
  SCB_CCSIDR = $E000ED80;
  SCB_CSSELR = $E000ED84;
  SCB_ICIALLU = $E000EF50;
  SCB_DCISW = $E000EF60;
  SCB_DCCISW = $E000EF74;
  SCB_CCR_DC_Msk = 1 shl 16;
  SCB_CCR_IC_Msk = 1 shl 17;

procedure __DSB; assembler; nostackframe; inline;
asm
  dsb
end;

procedure __ISB; assembler; nostackframe; inline;
asm
  isb
end;

procedure __DMB; assembler; nostackframe; inline;
asm
  dmb
end;

procedure __disable_irq; assembler; nostackframe; inline;
asm
  cpsid i
end;

procedure __WFI; assembler; nostackframe; inline;
asm
  wfi
end;

function SysTick_Config(Ticks: LongWord): LongWord;
begin
  if (Ticks = 0) or (Ticks > $01000000) then
    Exit(1);
  WRITE_REG(SysTick_LOAD, Ticks - 1);
  WRITE_REG(SysTick_VAL, 0);
  WRITE_REG(SysTick_CTRL, 7);
  Result := 0;
end;

procedure SCB_EnableICache;
begin
  if (READ_REG(SCB_CCR) and SCB_CCR_IC_Msk) <> 0 then
    Exit;
  __DSB;
  __ISB;
  WRITE_REG(SCB_ICIALLU, 0);
  __DSB;
  __ISB;
  MODIFY_REG(SCB_CCR, 0, SCB_CCR_IC_Msk);
  __DSB;
  __ISB;
end;

procedure SCB_EnableDCache;
var
  ccsidr: LongWord;
  sets, ways: LongInt;
begin
  if (READ_REG(SCB_CCR) and SCB_CCR_DC_Msk) <> 0 then
    Exit;
  WRITE_REG(SCB_CSSELR, 0);
  __DSB;
  ccsidr := READ_REG(SCB_CCSIDR);
  for sets := LongInt((ccsidr shr 13) and $7FFF) downto 0 do
    for ways := LongInt((ccsidr shr 3) and $3FF) downto 0 do
      { Cortex-M7 DCISW fields: set [13:5] and way [31:30]. }
      WRITE_REG(SCB_DCISW, (LongWord(sets and $1FF) shl 5) or
        (LongWord(ways and 3) shl 30));
  __DSB;
  MODIFY_REG(SCB_CCR, 0, SCB_CCR_DC_Msk);
  __DSB;
  __ISB;
end;

procedure SCB_DisableICache;
begin
  if (READ_REG(SCB_CCR) and SCB_CCR_IC_Msk) = 0 then
    Exit;
  __DSB;
  __ISB;
  MODIFY_REG(SCB_CCR, SCB_CCR_IC_Msk, 0);
  WRITE_REG(SCB_ICIALLU, 0);
  __DSB;
  __ISB;
end;

procedure SCB_DisableDCache;
var
  ccsidr: LongWord;
  sets, ways: LongInt;
begin
  if (READ_REG(SCB_CCR) and SCB_CCR_DC_Msk) = 0 then
    Exit;
  WRITE_REG(SCB_CSSELR, 0);
  __DSB;
  MODIFY_REG(SCB_CCR, SCB_CCR_DC_Msk, 0);
  __DSB;
  ccsidr := READ_REG(SCB_CCSIDR);
  for sets := LongInt((ccsidr shr 13) and $7FFF) downto 0 do
    for ways := LongInt((ccsidr shr 3) and $3FF) downto 0 do
      WRITE_REG(SCB_DCCISW, (LongWord(sets and $1FF) shl 5) or
        (LongWord(ways and 3) shl 30));
  __DSB;
  __ISB;
end;

end.
