.syntax unified
.cpu cortex-m0plus
.thumb

.section .init.interrupt_vectors,"a",%progbits
.balign 4
.global g_vectors
g_vectors:
  .word _stack_top, _START, Default_Handler, Default_Handler
  .word 0, 0, 0, 0, 0, 0, 0
  .word Default_Handler, 0, 0, Default_Handler, SysTick_Handler
  /* STM32G030 IRQ 0..31; unused/reserved slots stay zero. */
  .word Default_Handler, 0, Default_Handler, Default_Handler
  .word Default_Handler, Default_Handler, Default_Handler, Default_Handler
  .word 0, Default_Handler, Default_Handler, Default_Handler
  .word Default_Handler, Default_Handler, Default_Handler, 0
  .word Default_Handler, 0, 0, Default_Handler
  .word 0, Default_Handler, Default_Handler, Default_Handler
  .word Default_Handler, Default_Handler, Default_Handler, Default_Handler
  .word Default_Handler, 0, 0, 0

.section .text.startup,"ax",%progbits
.global _START
.type _START,%function
.thumb_func
_START:
  cpsid i
  ldr r0, =_etext
  ldr r1, =_data
  ldr r2, =_edata
1:
  cmp r1, r2
  bcs 2f
  ldrb r3, [r0]
  strb r3, [r1]
  adds r0, #1
  adds r1, #1
  b 1b
2:
  ldr r1, =_bss_start
  ldr r2, =_bss_end
  movs r3, #0
3:
  cmp r1, r2
  bcs 4f
  strb r3, [r1]
  adds r1, #1
  b 3b
4:
  ldr r0, =0xe000ed08
  ldr r1, =g_vectors
  str r1, [r0]
  dsb
  isb
  cpsie i
  bl PASCALMAIN
  b _haltproc
.size _START, .-_START
.ltorg

.global Default_Handler
.global _haltproc
.type Default_Handler,%function
.type _haltproc,%function
.thumb_func
Default_Handler:
.thumb_func
_haltproc:
  cpsid i
5:
  b 5b
.size _haltproc, .-_haltproc
