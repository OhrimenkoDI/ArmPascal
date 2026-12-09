unit MikroTimerRegistersF767;
{$mode objfpc}
interface
var
  TIM1_SMCR: System.LongWord absolute $40010008;
  TIM1_CCMR1_INPUT: System.LongWord absolute $40010018;
  TIM1_CR1: System.LongWord absolute $40010000;
  TIM1_DIER: System.LongWord absolute $4001000C;
  TIM1_CCER: System.LongWord absolute $40010020;
  TIM1_CNT: System.LongWord absolute $40010024;
  TIM1_PSC: System.LongWord absolute $40010028;
  TIM1_ARR: System.LongWord absolute $4001002C;
  TIM1_CCR1: System.LongWord absolute $40010034;
  TIM3_SMCR: System.LongWord absolute $40000408;
  TIM3_CCMR1_INPUT: System.LongWord absolute $40000418;
  TIM4_SMCR: System.LongWord absolute $40000808;
  TIM4_CCMR1_INPUT: System.LongWord absolute $40000818;
  TIM8_SMCR: System.LongWord absolute $40010408;
  TIM8_CCMR1_INPUT: System.LongWord absolute $40010418;
  TIM8_CR1: System.LongWord absolute $40010400;
  TIM8_DIER: System.LongWord absolute $4001040C;
  TIM8_SR: System.LongWord absolute $40010410;
  TIM8_CCER: System.LongWord absolute $40010420;
  TIM8_CNT: System.LongWord absolute $40010424;
  TIM8_PSC: System.LongWord absolute $40010428;
  TIM8_ARR: System.LongWord absolute $4001042C;
  TIM8_CCR1: System.LongWord absolute $40010434;

  TIM1_SR: System.LongWord absolute $40010010;

  TIM2_CR1: System.LongWord absolute $40000000;
  TIM2_DIER: System.LongWord absolute $4000000C;
  TIM2_SR: System.LongWord absolute $40000010;
  TIM2_CCER: System.LongWord absolute $40000020;
  TIM2_CNT: System.LongWord absolute $40000024;
  TIM2_PSC: System.LongWord absolute $40000028;
  TIM2_ARR: System.LongWord absolute $4000002C;
  TIM2_CCR1: System.LongWord absolute $40000034;

  TIM3_CR1: System.LongWord absolute $40000400;
  TIM3_DIER: System.LongWord absolute $4000040C;
  TIM3_SR: System.LongWord absolute $40000410;
  TIM3_CCER: System.LongWord absolute $40000420;
  TIM3_CNT: System.LongWord absolute $40000424;
  TIM3_PSC: System.LongWord absolute $40000428;
  TIM3_ARR: System.LongWord absolute $4000042C;
  TIM3_CCR1: System.LongWord absolute $40000434;
  TIM3_CCR2: System.LongWord absolute $40000438;
  TIM3_CCR3: System.LongWord absolute $4000043C;
  TIM3_CCR4: System.LongWord absolute $40000440;

  TIM4_CR1: System.LongWord absolute $40000800;
  TIM4_DIER: System.LongWord absolute $4000080C;
  TIM4_SR: System.LongWord absolute $40000810;
  TIM4_CCER: System.LongWord absolute $40000820;
  TIM4_CNT: System.LongWord absolute $40000824;
  TIM4_PSC: System.LongWord absolute $40000828;
  TIM4_ARR: System.LongWord absolute $4000082C;
  TIM4_CCR1: System.LongWord absolute $40000834;

  TIM5_CR1: System.LongWord absolute $40000C00;
  TIM5_DIER: System.LongWord absolute $40000C0C;
  TIM5_SR: System.LongWord absolute $40000C10;
  TIM5_CCER: System.LongWord absolute $40000C20;
  TIM5_CNT: System.LongWord absolute $40000C24;
  TIM5_PSC: System.LongWord absolute $40000C28;
  TIM5_ARR: System.LongWord absolute $40000C2C;
  TIM5_CCR1: System.LongWord absolute $40000C34;

  TIM9_CR1: System.LongWord absolute $40014000;
  TIM9_DIER: System.LongWord absolute $4001400C;
  TIM9_CNT: System.LongWord absolute $40014024;
  TIM9_PSC: System.LongWord absolute $40014028;
  TIM9_ARR: System.LongWord absolute $4001402C;
  TIM9_CCR1: System.LongWord absolute $40014034;
  TIM9_CCR2: System.LongWord absolute $40014038;

  APCF767TIMERSAPB1ENR: System.LongWord absolute $40023840;
  APCF767TIMERSAPB2ENR: System.LongWord absolute $40023844;
implementation
end.
