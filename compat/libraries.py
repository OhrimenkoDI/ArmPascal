"""Explicit, checked selection of owned runtime units; never load .emcl files."""
from dataclasses import dataclass
from pathlib import Path
from .callback_project import Module
from .scoped_aliases import declared_names

ROOT=Path(__file__).resolve().parents[1]
LIBRARY_IDS=('gpio-f401','gpio-f767','gpio-h7','bit-ops-f767','bit-ops-h743','nvic-f401','nvic-f767','nvic-h743','systick-f401','systick-f767','systick-h7','serial-reads-f401','dma-config-f401','dma-buffers-f401','uart1-f401','uart2-rx-dma-f767','uart-f767','timer-registers-f767','eeprom-registers-f767','i2c2-f767','can1-f767','pwm-goz-f767','pow-goz-f767','window-io-f767','goz-commands-f767','startup-fp-goz-f767','i2c1-f401','timer-input-f401','dma1-flags-f401','tim3-pins-f401','tim3-registers-f401','dma1-config-f401','dma1-buffers-f401','dma1-start-f401','timer-tick-f401','delay-f401','clock-f401','clock-hse25-f401','integer-sqrt-f401','delay-f767','clock-hse8-f767','clock-tree-h7','clock-hse25-h743','clock-registers-h7','delay-hse25-h7','uart-dma-registers-h7','i2c-registers-h7','timer-registers-h7','uart-init-h743','legacy-atan2-h743','spi1-h743','i2c-init-h743','exti-registers-h743','sdmmc-registers-h743','flash-registers-h743')


@dataclass(frozen=True)
class RuntimeLibrary:
    id: str
    unit: str
    source: Path
    names: frozenset[str]
    contract: str


def resolve_libraries(ids=(),target=None):
    ids=tuple(ids)
    if {'uart1-f401','i2c1-f401','delay-f401','clock-hse25-f401'}.intersection(ids) and 'clock-f401' not in ids:
        ids=('clock-f401', *ids)
    if {'uart-f767', 'pwm-goz-f767'}.intersection(ids) and 'delay-f767' not in ids:
        ids=('delay-f767', *ids)
    if {'clock-hse25-h743','delay-hse25-h7','uart-init-h743','i2c-init-h743'}.intersection(ids) and 'clock-tree-h7' not in ids:
        ids=('clock-tree-h7', *ids)
    if {'uart-dma-registers-h7','timer-registers-h7','spi1-h743','exti-registers-h743','sdmmc-registers-h743'}.intersection(ids) and 'clock-registers-h7' not in ids:
        ids=('clock-registers-h7', *ids)
    bit_targets = {'bit-ops-f767': 'STM32F767ZI', 'bit-ops-h743': 'STM32H743VI'}
    result=[];seen=set()
    for name in ids:
        if name not in LIBRARY_IDS:raise ValueError('LIB001: Unknown owned runtime library: '+str(name))
        if name in seen:raise ValueError('LIB001: Duplicate runtime library selection: '+name)
        seen.add(name)
        if name in bit_targets:
            if target != bit_targets[name]:
                raise ValueError(f'LIB001: {name} requires {bit_targets[name]}')
            result.append(RuntimeLibrary(name,'MikroBitOpsF767',ROOT/'libraries/stm32/MikroBitOpsF767.pas',
                                         frozenset({'setbit','clearbit','testbit'}),
                                         'One checked DWord read and write for bit indices 0 through 31'))
            continue
        if name=='gpio-f767':
            if target!='STM32F767ZI':
                raise ValueError('LIB001: gpio-f767 requires STM32F767ZI')
            names={'gpio_digital_input','gpio_digital_output','gpioc_odr'}
            names.update(f'gpio{port}_base' for port in 'abcdefg')
            names.update('_gpio_pinmask_'+str(i) for i in range(16))
            names.update(('_gpio_pinmask_low','_gpio_pinmask_high','_gpio_pinmask_all'))
            result.append(RuntimeLibrary(name,'MikroGPIOF767',ROOT/'libraries/stm32/MikroGPIOF767.pas',frozenset(names),
                'GPIO A through G digital input and push-pull output; selected pulls cleared, explicit RCC readback'))
            continue
        if name=='gpio-h7':
            from .gpio import H7_PORTS
            if target not in H7_PORTS:
                raise ValueError('LIB001: gpio-h7 requires STM32H743VI or STM32H723ZG')
            names = {'gpio_digital_input','gpio_digital_output'}
            names.update(f'gpio{port.lower()}_base' for port in H7_PORTS[target])
            names.update(f'_gpio_pinmask_{i}' for i in range(16))
            names.update(('_gpio_pinmask_low','_gpio_pinmask_high','_gpio_pinmask_all'))
            result.append(RuntimeLibrary(name, 'MikroGPIOH7', ROOT/'libraries/stm32/MikroGPIOH7.pas',
                                         frozenset(names), 'GPIO on AHB4 with clock readback and checked digital mode'))
            continue
        if name=='uart-dma-registers-h7':
            from .h7_uart_dma_registers import OWNED, TARGETS, UNIT
            if target not in TARGETS:
                raise ValueError('LIB001: uart-dma-registers-h7 requires STM32H743VI or STM32H723ZG')
            result.append(RuntimeLibrary(name, UNIT, ROOT/'compat/h7_uart_dma_registers.py', OWNED,
                                         'H7 UART, DMA1/2 and DMAMUX1 addresses with checked bit access policies'))
            continue
        if name=='i2c-registers-h7':
            from .h7_i2c_registers import OWNED, TARGETS, UNIT
            if target not in TARGETS:
                raise ValueError('LIB001: i2c-registers-h7 requires STM32H743VI or STM32H723ZG')
            result.append(RuntimeLibrary(name, UNIT, ROOT/'compat/h7_i2c_registers.py', OWNED,
                                         'I2C1 through I2C4 word registers and explicit checked bit access'))
            continue
        if name=='flash-registers-h743':
            from .h743_flash import OWNED, UNIT
            if target!='STM32H743VI':
                raise ValueError('LIB001: flash-registers-h743 requires STM32H743VI')
            result.append(RuntimeLibrary(name, UNIT, ROOT/'compat/h743_flash.py', OWNED,
                                         'H743 bank 2 Flash status, write-only words and checked control bits'))
            continue
        if name=='sdmmc-registers-h743':
            from .h743_sdmmc import OWNED, UNIT
            if target!='STM32H743VI':
                raise ValueError('LIB001: sdmmc-registers-h743 requires STM32H743VI')
            result.append(RuntimeLibrary(name, UNIT, ROOT/'compat/h743_sdmmc.py', OWNED,
                                         'SDMMC1 word registers, RCC enable/reset and D-cache guard'))
            continue
        if name=='exti-registers-h743':
            from .h743_exti import OWNED, UNIT
            if target!='STM32H743VI':
                raise ValueError('LIB001: exti-registers-h743 requires STM32H743VI')
            result.append(RuntimeLibrary(name, UNIT, ROOT/'compat/h743_exti.py', OWNED,
                                         'EXTI GPIO routes, CPU1 pending masks and checked write-one clear'))
            continue
        if name=='i2c-init-h743':
            if target!='STM32H743VI':
                raise ValueError('LIB001: i2c-init-h743 requires STM32H743VI')
            names = frozenset({'i2c1_init_advanced','i2c2_init_advanced','i2c4_init_advanced',
                               'end_mode_restart','end_mode_stop',
                               '_gpio_module_i2c1_pb89','_gpio_module_i2c2_pb10_11','_gpio_module_i2c4_pd12_13'})
            result.append(RuntimeLibrary(name, 'MikroI2CInitH743', ROOT/'libraries/stm32/MikroI2CInitH743.pas',
                                         names, 'I2C1/2/4 open-drain pin routes and 100 kHz APB-derived timing'))
            continue
        if name=='spi1-h743':
            from .h743_spi1 import OWNED, TARGET, UNIT
            if target!=TARGET:
                raise ValueError(f'LIB001: spi1-h743 requires {TARGET}')
            result.append(RuntimeLibrary(name, UNIT, ROOT/'libraries/stm32/MikroSPI1H743.pas',
                                         frozenset(OWNED), 'SPI1 register words and PB3/PB4/PD7 master setup'))
            continue
        if name=='legacy-atan2-h743':
            if target!='STM32H743VI':
                raise ValueError('LIB001: legacy-atan2-h743 requires STM32H743VI')
            result.append(RuntimeLibrary(name, 'MikroTrigH743', ROOT/'libraries/stm32/MikroTrigH743.pas',
                                         frozenset({'atan2'}), 'Legacy binary32 atan2 with X, Y argument order'))
            continue
        if name=='uart-init-h743':
            from .h743_uart_init import OWNED, TARGET, UNIT
            if target!=TARGET:
                raise ValueError(f'LIB001: uart-init-h743 requires {TARGET}')
            result.append(RuntimeLibrary(name, UNIT, ROOT/'libraries/stm32/MikroUARTInitH743.pas', OWNED,
                                         'Six verified UART pin pairs, APB clock and 8N1'))
            continue
        if name=='timer-registers-h7':
            from .h7_timer_registers import OWNED, TARGET, UNIT
            if target!=TARGET:
                raise ValueError(f'LIB001: timer-registers-h7 requires {TARGET}')
            result.append(RuntimeLibrary(name, UNIT, ROOT/'compat/h7_timer_registers.py', OWNED,
                                         'TIM2 and TIM13 words and checked update flag handling'))
            continue
        if name=='clock-registers-h7':
            if target not in ('STM32H743VI', 'STM32H723ZG'):
                raise ValueError('LIB001: clock-registers-h7 requires STM32H743VI or STM32H723ZG')
            source = ROOT/'libraries/stm32/MikroClockRegistersH7.pas'
            registers = frozenset(line.strip().split(':',1)[0].lower()
                                  for line in source.read_text(encoding='ascii').splitlines() if ' absolute ' in line)
            from .h7_dma_clock import OWNED
            if target == 'STM32H743VI':
                from .h7_gpio_inputs import H743_WORDS
                registers |= H743_WORDS
            result.append(RuntimeLibrary(name, 'MikroClockRegistersH7', source, registers | OWNED,
                                         'Named 32-bit volatile RCC, PWR and GPIOA/E registers at verified addresses'))
            continue
        if name=='clock-hse25-h743':
            if target != 'STM32H743VI':
                raise ValueError('LIB001: clock-hse25-h743 requires STM32H743VI')
            result.append(RuntimeLibrary(name, 'MikroClockHse25H743', ROOT/'libraries/stm32/MikroClockHse25H743.pas',
                                         frozenset({'apcstarth743hse25'}),
                                         'Select a checked 240 or 400 MHz HSE25 configuration with optional SDMMC PLL2'))
            continue
        if name=='clock-tree-h7':
            if target not in ('STM32H743VI', 'STM32H723ZG'):
                raise ValueError('LIB001: clock-tree-h7 requires STM32H743VI or STM32H723ZG')
            result.append(RuntimeLibrary(name, 'MikroClockTreeH7', ROOT/'libraries/stm32/MikroClockTreeH7.pas',
                                         frozenset({'apcreadh7clocks', 'th7clocktree'}),
                                         'Read RCC SYSCLK, core, AHB and APB1-4 rates without changing hardware'))
            continue
        if name=='clock-hse8-f767':
            if target!='STM32F767ZI':
                raise ValueError('LIB001: clock-hse8-f767 requires STM32F767ZI')
            result.append(RuntimeLibrary(name,'MikroClockHse8F767',ROOT/'libraries/stm32/MikroClockHse8F767.pas',
                frozenset(), 'Reset-stage 216 MHz PLL and 54/108 MHz APB from the Nucleo external 8 MHz bypass input'))
            continue
        if name=='delay-hse25-h7':
            if target not in ('STM32H743VI','STM32H723ZG'):
                raise ValueError('LIB001: delay-hse25-h7 requires STM32H743VI or STM32H723ZG')
            result.append(RuntimeLibrary(name,'MikroDelayF767',ROOT/'libraries/stm32/MikroDelayF767.pas',
                                         frozenset({'delay_ms','delay_1sec'}),
                                         'DWT delays at the active M7 core clock, with a board HSE of 25 MHz'))
            continue
        if name=='delay-f767':
            if target!='STM32F767ZI':
                raise ValueError('LIB001: delay-f767 requires STM32F767ZI')
            names = frozenset({'clock_mhz','apcreadf767clock','delay_ms','delay_1sec'})
            result.append(RuntimeLibrary(name,'MikroDelayF767',ROOT/'libraries/stm32/MikroDelayF767.pas',names,
                'Nominal STM32F767 HCLK and APB rates for Nucleo HSE8; DWT millisecond delays without resetting CYCCNT'))
            continue
        if name=='uart-f767':
            if target!='STM32F767ZI':
                raise ValueError('LIB001: uart-f767 requires STM32F767ZI')
            names = frozenset({'uart2_init_advanced', 'uart5_init_advanced', '_uart_8_bit_data',
                               '_uart_9_bit_data', '_uart_noparity', '_uart_one_stopbit',
                               '_gpio_module_uart2_pd56', '_gpio_module_uart5_pc12_pd2'})
            result.append(RuntimeLibrary(name,'MikroUARTF767',ROOT/'libraries/stm32/MikroUARTF767.pas',
                                         names, 'USART2 PD5/PD6 and UART5 PC12/PD2, APB1 kernel clock'))
            continue
        if name=='pow-goz-f767':
            if target!='STM32F767ZI':
                raise ValueError('LIB001: pow-goz-f767 requires STM32F767ZI')
            result.append(RuntimeLibrary(name,'MikroPowGozF767',ROOT/'libraries/stm32/MikroPowGozF767.pas',
                                         frozenset({'pow'}), 'Binary32 power with the GOZ-Window legacy zero and negative-base rules'))
            continue
        if name=='startup-fp-goz-f767':
            if target!='STM32F767ZI':
                raise ValueError('LIB001: startup-fp-goz-f767 requires STM32F767ZI')
            result.append(RuntimeLibrary(name,'MikroGozWindowStartupFP',ROOT/'libraries/stm32/MikroGozWindowStartupFP.pas',
                                         frozenset({'gozwindowinitfp'}), 'Pinned GOZ-Window W7 Real32 and FPSCR startup replay'))
            continue
        if name=='window-io-f767':
            if target!='STM32F767ZI':
                raise ValueError('LIB001: window-io-f767 requires STM32F767ZI')
            result.append(RuntimeLibrary(name,'MikroGozWindowIOF767',ROOT/'libraries/stm32/MikroGozWindowIOF767.pas',
                                         frozenset({'apcsamplewindowinputs','apcdrivewindowoutputs'}),
                                         'Ordered fixed W7 DTCM and 32-bit GPIO I/O'))
            continue
        if name=='goz-commands-f767':
            if target!='STM32F767ZI':
                raise ValueError('LIB001: goz-commands-f767 requires STM32F767ZI')
            result.append(RuntimeLibrary(name,'MikroGozWindowCommands',ROOT/'libraries/stm32/MikroGozWindowCommands.pas',
                                         frozenset({'gozwindowcommand'}), 'Pinned GOZ-Window W7 prefix selection'))
            continue
        if name=='timer-registers-f767':
            from .f767_timer_registers import ALIASES, REGISTERS, TARGET, UNIT
            if target!=TARGET:
                raise ValueError(f'LIB001: {name} requires {TARGET}')
            result.append(RuntimeLibrary(name,UNIT,ROOT/'libraries/stm32'/f'{UNIT}.pas',
                frozenset({*ALIASES,*REGISTERS}), 'Word access for TIM2 through TIM5 and checked bit aliases'))
            continue
        if name=='can1-f767':
            if target!='STM32F767ZI':
                raise ValueError(f'LIB001: {name} requires STM32F767ZI')
            names=frozenset({'can1initializeadvanced','can1setoperationmode','cansetfilter','cansetmask',
                'can1read','can1write','_gpio_module_can1_pd01','_can_operatingmode_initialization',
                '_can_operatingmode_normal','_can_filter_enabled','_can_tx_std_frame','_can_tx_xtd_frame',
                '_can_tx_no_rtr_frame','_can_config_automatic_retransmission',
                '_can_config_rx_fifo_not_locked_on_overrun','_can_config_time_triggered_mode_disabled',
                '_can_config_tx_fifo_priority_by_idintifier','_can_config_wake_up'})
            result.append(RuntimeLibrary(name,'MikroCAN1F767',ROOT/'libraries/stm32/MikroCAN1F767.pas',names,
                 'GOZ-G2T CAN1 on PD0/PD1 with bounded mode transitions and byte-exact frame fields'))
            continue
        if name=='i2c2-f767':
            if target!='STM32F767ZI':
                raise ValueError(f'LIB001: {name} requires STM32F767ZI')
            names=frozenset({'i2c2_init_advanced','i2c2_start','i2c2_read','i2c2_write',
                '_gpio_module_i2c2_pf10','end_mode_stop','end_mode_restart',
                '_i2c_timeout_rd','_i2c_timeout_wr','_i2c_timeout_init'})
            result.append(RuntimeLibrary(name,'MikroI2C2F767',ROOT/'libraries/stm32/MikroI2C2F767.pas',names,
                'I2C2 PF1/PF0 at 100 kHz with bounded polling and DMA-compatible initialization'))
            continue
        if name=='eeprom-registers-f767':
            from .goz_f767_eeprom_regs import REGISTER_ADDRESSES, TARGET, UNIT, pascal_register
            if target!=TARGET:
                raise ValueError(f'LIB001: {name} requires {TARGET}')
            names=frozenset(pascal_register(reg).lower() for reg in REGISTER_ADDRESSES
                            if not reg.endswith(('rxdr','txdr')))
            result.append(RuntimeLibrary(name,UNIT,ROOT/'libraries/stm32'/f'{UNIT}.pas',names,
                'I2C2 and DMA1 streams 3 and 4 register words for the pinned EEPROM units'))
            continue
        if name=='pwm-goz-f767':
            if target!='STM32F767ZI':
                raise ValueError('LIB001: pwm-goz-f767 requires STM32F767ZI')
            names = frozenset({'pwm_tim1_init', 'pwm_tim1_start', 'pwm_tim1_set_duty',
                               'pwm_tim2_start', 'pwm_tim3_start', 'pwm_tim4_start', 'pwm_tim5_start', 'pwm_tim9_start',
                               'gpio_alternate_function_enable', '_pwm_channel1', '_pwm_channel2', '_pwm_channel3', '_pwm_channel4',
                               '_pwm_non_inverted', '_pwm_inverted', '_gpio_module_tim1_pa9',
                               '_gpio_module_tim1_pb14', '_gpio_module_tim2_pa5', '_gpio_module_tim3_pa6',
                               '_gpio_module_tim3_pc6', '_gpio_module_tim3_pc7', '_gpio_module_tim3_pb0', '_gpio_module_tim3_pc9',
                               '_gpio_module_tim4_pb6', '_gpio_module_tim5_pa0', '_gpio_module_tim9_pe5', '_gpio_module_tim9_pe6',
                               '_gpio_module_tim1_pe9', '_gpio_module_tim1_pe11', '_gpio_module_tim8_pc6', '_gpio_module_tim8_pc7', '_gpio_module_tim3_pb4', '_gpio_module_tim3_pb5', '_gpio_module_tim4_pd12', '_gpio_module_tim4_pd13'})
            result.append(RuntimeLibrary(name,'MikroPWMGozF767',ROOT/'libraries/stm32/MikroPWMGozF767.pas',
                                         names, 'Checked PWM pin/channel combinations for GOZ-Window and GOZ-Shuttle'))
            continue
        if name=='uart2-rx-dma-f767':
            from .uart2_rx_dma_f767 import OWNED,TARGET
            if target!=TARGET:
                raise ValueError(f'LIB001: {name} requires {TARGET}')
            result.append(RuntimeLibrary(name,'MikroUART2RxDMAF767',ROOT/'libraries/stm32/MikroUART2RxDMAF767.pas',frozenset(OWNED),
                'USART2 DMA1 Stream 5 circular RX; checked memory placement and hardware state before M0AR/NDTR and EN'))
            continue
        if name in ('systick-f401','systick-f767','systick-h7'):
            from .systick import H7_OWNED, OWNED
            devices = {
                'systick-f401': ('STM32F401CC','STM32F401RC','STM32F401RE'),
                'systick-f767': ('STM32F767ZI',),
                'systick-h7': ('STM32H743VI','STM32H723ZG'),
            }[name]
            if target not in devices:
                raise ValueError('LIB001: '+name+' requires an explicit '+ '/'.join(devices)+' target')
            names = OWNED | {'apcsystickreadelapsed'} if name=='systick-f767' else OWNED
            if name == 'systick-h7':
                names = names | H7_OWNED
            result.append(RuntimeLibrary(name,'MikroSysTickF401',ROOT/'libraries/stm32/MikroSysTickF401.pas',frozenset(names),
                'SysTick word MMIO; checked literal writes, direct reads and bounded F767 elapsed counter; CTRL read clears COUNTFLAG, VAL write clears current/COUNTFLAG; field RMW is not atomic'))
            continue
        if name in ('nvic-f401','nvic-f767','nvic-h743'):
            unit, devices = {
                'nvic-f401': ('MikroNVICF401', ('STM32F401CC','STM32F401RC','STM32F401RE')),
                'nvic-f767': ('MikroNVICF767', ('STM32F767ZI',)),
                'nvic-h743': ('MikroNVICH743', ('STM32H743VI',)),
            }[name]
            if target not in devices:
                raise ValueError('LIB001: '+name+' requires an explicit '+ '/'.join(devices)+' target')
            from .interrupts import vector_table
            names = {vector_name.lower() for row in vector_table(target)
                     if row['vectorIndex'] >= 16 and row['stHandler'] != '0'
                     for vector_name in (row['legacyName'], *row.get('aliases', ()))}
            names.update(('nvic_intenable','nvic_intdisable'))
            if name in ('nvic-f767','nvic-h743'):
                names.add('nvic_setintpriority')
            if name=='nvic-f767':
                names.add('_nvic_int_priority_lvl7')
            result.append(RuntimeLibrary(name,unit,ROOT/'libraries/stm32'/f'{unit}.pas',frozenset(names),
                f'{unit[-4:]} valid external vector indices only; checked IVT-16, write-one ISER/ICER, DSB/ISB after disable; invalid/system/reserved values Halt(206) before NVIC access'))
            continue
        if target not in ('STM32F401CC','STM32F401RC','STM32F401RE'):
            raise ValueError('LIB001: '+name+' requires an explicit STM32F401CC/RC/RE target')
        if name=='integer-sqrt-f401':
            from .integer_sqrt import HELPER
            result.append(RuntimeLibrary(name,'MikroIntegerSqrtF401',ROOT/'libraries/stm32/MikroIntegerSqrtF401.pas',
                frozenset({HELPER}), 'F401 binary32 square root assigned directly to a legacy 16-bit Integer'))
            continue
        if name=='clock-f401':
            result.append(RuntimeLibrary(name,'MikroClockF401',ROOT/'libraries/stm32/MikroClockF401.pas',
                frozenset({'apcreadf401clock','apcreadf401apb1clock','apcsetf401hsefrequency'}),
                'Read nominal active HSI, configured HSE, or PLL and decode AHB/APB prescalers'))
            continue
        if name=='i2c1-f401':
            from .f401_i2c_bits import ALIASES as I2C1_BITS
            from .f401_i2c_cr1 import OWNED as CR1_NAMES
            from .dma1_config import I2C1_PAR, PERIPHERAL
            address_names = (I2C1_PAR.keys() - PERIPHERAL.keys()) | {'i2c1_dr'} if 'dma1-config-f401' in ids else set()
            result.append(RuntimeLibrary(name,'MikroI2C1F401',ROOT/'libraries/stm32/MikroI2C1F401.pas',
                frozenset(I2C1_BITS) | CR1_NAMES | address_names | frozenset({'i2c1_init_advanced', '_gpio_module_i2c1_pb89', 'apci2c1write', 'tf401i2cwriteresult',
                           'i2c1ok', 'i2c1invalid', 'i2c1busy', 'i2c1nack', 'i2c1arbitrationlost', 'i2c1busfault', 'i2c1timeout'}),
                'I2C1 on PB8/PB9 at 100 kHz from APB1 with a bounded polling write'))
            continue
        if name=='clock-hse25-f401':
            result.append(RuntimeLibrary(name,'MikroClockHse25F401',ROOT/'libraries/stm32/MikroClockHse25F401.pas',
                frozenset(), 'Opt-in reset-stage 84 MHz PLL startup for a board with a 25 MHz crystal'))
            continue
        if name=='delay-f401':
            result.append(RuntimeLibrary(name,'MikroDelayF401',ROOT/'libraries/stm32/MikroDelayF401.pas',
                frozenset({'delay_1ms','delay_ms'}), 'Millisecond delays from nominal active F401 HCLK via the DWT cycle counter'))
            continue
        if name=='timer-tick-f401':
            from .timer_tick import OWNED
            if 'nvic-f401' not in ids:
                raise ValueError('LIB001: timer-tick-f401 requires nvic-f401')
            result.append(RuntimeLibrary(name,'MikroTimerTickF401',ROOT/'libraries/stm32/MikroTimerTickF401.pas',frozenset(OWNED),
                'Dedicated TIM2 update timer, prescaler priming and UIF write-zero clear'))
            continue
        if name=='dma1-start-f401':
            from .dma1_start import HELPER
            if not {'dma1-buffers-f401','tim3-registers-f401'}.issubset(ids):
                raise ValueError('LIB001: dma1-start-f401 requires dma1-buffers-f401 and tim3-registers-f401')
            result.append(RuntimeLibrary(name,'MikroDMA1StartF401',ROOT/'libraries/stm32/MikroDMA1StartF401.pas',frozenset({HELPER}),
                'Paired four-stream DMA1 TIM3 start, common request gating and NDTR reload'))
            continue
        if name=='dma1-buffers-f401':
            from .dma1_buffers import OWNED
            if 'dma1-config-f401' not in ids:
                raise ValueError('LIB001: dma1-buffers-f401 requires dma1-config-f401')
            result.append(RuntimeLibrary(name,'MikroDMA1BuffersF401',ROOT/'libraries/stm32/MikroDMA1BuffersF401.pas',frozenset(OWNED),
                'Paired M0AR/NDTR for static zero-based Word arrays and disabled DMA1 streams'))
            continue
        if name=='dma1-config-f401':
            from .dma1_config import OWNED
            result.append(RuntimeLibrary(name,'MikroDMA1ConfigF401',ROOT/'libraries/stm32/MikroDMA1ConfigF401.pas',frozenset(OWNED),
                'DMA1 clock and verified disabled-stream configuration for TIM3'))
            continue
        if name=='tim3-registers-f401':
            from .tim3_registers import OWNED
            result.append(RuntimeLibrary(name,'MikroTIM3RegistersF401',ROOT/'libraries/stm32/MikroTIM3RegistersF401.pas',frozenset(OWNED),
                'Checked TIM3 control fields, 16-bit counters and write-one update generation'))
            continue
        if name=='tim3-pins-f401':
            from .tim3_pins import OWNED
            result.append(RuntimeLibrary(name,'MikroTIM3PinsF401',ROOT/'libraries/stm32/MikroTIM3PinsF401.pas',frozenset(OWNED),
                'TIM3 APB1 clock and PA6/PA7/PB0 AF2 mux with explicit clock barriers'))
            continue
        if name=='dma1-flags-f401':
            from .dma1_flags import OWNED
            result.append(RuntimeLibrary(name,'MikroDMA1FlagsF401',ROOT/'libraries/stm32/MikroDMA1FlagsF401.pas',frozenset(OWNED),
                'Named DMA1 status tests and single-word W1C only'))
            continue
        if name=='timer-input-f401':
            from .timer_inputs import OWNED
            result.append(RuntimeLibrary(name,'MikroTimerInputsF401',ROOT/'libraries/stm32/MikroTimerInputsF401.pas',frozenset(OWNED),
                'Dedicated PA8/TIM1 and PA0/TIM5 TI1 external pulse counters and checked-width CNT reads'))
            continue
        if name=='uart1-f401':
            names=frozenset(('uart1_init_advanced', '_uart_8_bit_data', '_uart_noparity', '_uart_one_stopbit',
                             '_gpio_module_uart1_pb67', 'tarmikrouart1pins'))
            result.append(RuntimeLibrary(name,'MikroUART1F401',ROOT/'libraries/stm32/MikroUART1F401.pas',names,
                'USART1 8N1 on PB6/PB7 AF7; BRR derived from the active RCC clock and both bus prescalers'))
            continue
        if name=='dma-buffers-f401':
            from .dma_buffers import OWNED
            if 'dma-config-f401' not in ids:
                raise ValueError('LIB001: dma-buffers-f401 requires dma-config-f401')
            result.append(RuntimeLibrary(name,'MikroDMABuffersF401',ROOT/'libraries/stm32/MikroDMABuffersF401.pas',frozenset(OWNED),
                'Paired M0AR/NDTR and checked USART1 stream start for static Char buffers; bounded TX copy count'))
            continue
        if name=='dma-config-f401':
            from .dma_config import OWNED
            result.append(RuntimeLibrary(name,'MikroDMAConfigF401',ROOT/'libraries/stm32/MikroDMAConfigF401.pas',frozenset(OWNED),
                'DMA2 clock enable, stream 5/7 disable and EN polling, and checked configuration and USART1 PAR binding only when EN=0'))
            continue
        if name=='serial-reads-f401':
            from .serial_reads import OWNED
            result.append(RuntimeLibrary(name,'MikroSerialReadsF401',ROOT/'libraries/stm32/MikroSerialReadsF401.pas',frozenset(OWNED),
                'One word load per USART1_SR/DR or DMA2_S5NDTR read; preserves source order for separate assignments'))
            continue
        names={'gpio_config','gpio_digital_input','gpio_digital_output','gpioa_base','gpiob_base','gpioc_base'}
        names.update('_gpio_cfg_'+field for field in ('mode_input','mode_output','otype_pp','otype_od','pull_no','pull_up','pull_down',
                                                     'speed_low','speed_medium','speed_fast','speed_high','speed_max',
                                                     'speed_2mhz','speed_10mhz','speed_50mhz','speed_100mhz'))
        names.update('_gpio_pinmask_'+str(i) for i in range(16))
        names.update(('_gpio_pinmask_low','_gpio_pinmask_high','_gpio_pinmask_all'))
        result.append(RuntimeLibrary(name,'MikroGPIOF401',ROOT/'libraries/stm32/MikroGPIOF401.pas',frozenset(names),
            'Checked F401 GPIO A/B/C input/output, explicit drive, speed and pull settings; uniform pulls for all masks'))
    return tuple(result)


def validate_library_names(tokens,path,libraries,*,approved_with=None):
    if not libraries:return
    from .frontend import CompatibilityError
    module=Module(tokens,path);keys=module.keys
    owned=set().union(*(lib.names|{lib.unit.lower()} for lib in libraries))
    def fail(i,message):raise CompatibilityError(path,tokens[i],'MP023',message)
    if module.name in owned:fail(1,'Module name conflicts with the selected owned runtime library')
    from .f767_timer_registers import LIBRARY as F767_TIMER_LIBRARY, SNAPSHOT_FIELDS
    timer_fields = SNAPSHOT_FIELDS if any(lib.id==F767_TIMER_LIBRARY for lib in libraries) else set()
    conflicts = [index for index in sorted(declared_names(module)) if keys[index] in owned]
    if timer_fields and any(keys[index] in timer_fields for index in conflicts):
        from .record_members import definitions
        records = definitions(module)
        conflicts = [index for index in conflicts if not (keys[index] in timer_fields and any(
            record['start']<index<record['end'] and record['fields'] is not None
            and record['fields'].get(keys[index])==('named','dword') for record in records))]
    if any(lib.id=='uart-dma-registers-h7' for lib in libraries):
        from .h7_uart_dma_registers import matches_explicit_alias
        conflicts = [index for index in conflicts if not matches_explicit_alias(keys, index)]
    if any(lib.id=='i2c-registers-h7' for lib in libraries):
        from .h7_i2c_registers import ALIASES, REGISTERS
        from .h7_uart_dma_registers import matches_explicit_alias
        conflicts = [index for index in conflicts if not matches_explicit_alias(keys,index,ALIASES,REGISTERS)]
    if any(lib.id=='exti-registers-h743' for lib in libraries):
        from .h743_exti import ALIASES, BIT_REGISTERS
        from .h7_uart_dma_registers import matches_explicit_alias
        conflicts = [index for index in conflicts if not matches_explicit_alias(keys,index,ALIASES,BIT_REGISTERS)]
    for index in conflicts:
        fail(index,'Declaration shadows a selected runtime library identifier: '+tokens[index].text)
    for dep,index in module.imports:
        if dep in {lib.unit.lower() for lib in libraries}:
            fail(index,'The selected runtime unit is injected automatically; explicit runtime USES is not supported in legacy sources')
    for i in range(len(keys)-1):
        if keys[i:i+2]==['=','(']:
            end=next((j for j in range(i+2,len(keys)) if keys[j]==')'),len(keys))
            for j in range(i+2,end):
                if keys[j] in owned:fail(j,'Enum/aggregate names may shadow a selected runtime library identifier')
    if not owned.intersection(keys):
        return

    from .with_scopes import named_label_positions,structured_with_end

    for i,key in enumerate(keys):
        if key in ('class','object'):
            fail(i,'Runtime library names in object/class scopes require a full scope checker')
        if key=='label':
            names = named_label_positions(tokens,keys,i)
            if names is None:
                fail(i,'Runtime libraries require an explicit list of named labels')
            for j in names:
                if keys[j] in owned:
                    fail(j,'Label shadows a selected runtime library identifier: '+tokens[j].text)
        if key=='with':
            end = structured_with_end(tokens,keys,i,approved_with)
            if end is None:
                fail(i,'Runtime libraries require a structured WITH Name DO BEGIN ... END scope')
            for j in range(i+1,end):
                if keys[j] in owned:
                    fail(j,'Runtime library identifier may be shadowed inside WITH: '+tokens[j].text)
