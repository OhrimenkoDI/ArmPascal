unit MikroTimerRegistersF767;
{$mode objfpc}
interface
var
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

  APCF767TIMERSAPB1ENR: System.LongWord absolute $40023840;
implementation
end.
