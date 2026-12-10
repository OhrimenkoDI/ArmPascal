# STM32H7. UART, DMA и нулевой указатель

## Регистры UART, DMA и DMAMUX

Опция `uart-dma-registers-h7` добавляет 192 имени 32-битных
регистров USART1/2/3/6, UART4/7, DMA1/2 и DMAMUX1 на H743VI
и H723ZG. Адреса и позиции битов взяты из таблиц ST. Изменение
обычного управляющего бита выполняет чтение и запись одного слова.
Сравнения статусных битов сохраняют отдельные чтения даже внутри
одного логического выражения.
[CMSIS STM32H743](https://pigweed.googlesource.com/third_party/github/STMicroelectronics/cmsis_device_h7/+/834d18ff6b79e72e6ed93cc87a9f6b2d22e3340c/Include/stm32h743xx.h).
[CMSIS STM32H723](https://pigweed.googlesource.com/third_party/github/STMicroelectronics/cmsis_device_h7/+/834d18ff6b79e72e6ed93cc87a9f6b2d22e3340c/Include/stm32h723xx.h).

В архивном RFGrountH743 SHA-256
`06d5d3337a903b0c766386c20c22446910b9cc67a41baa122748ccb8e70b3779`
присваивание `ORECF_UART4_ICR_bit := 1` выполняет LDR, ORR и STR
по адресам `0x0800ECBE…0x0800ECC6`. Для ICR и RQR ARM Pascal пишет
только маску требуемого действия. В машинной пробе для ICR и RQR
проверены четыре записи и отсутствие чтений. Адреса RDR/TDR
записываются в PAR как указатели, преобразованные в 32-битные
адреса. При настройке PAR обращений к регистрам данных UART нет.
[RM0433, действия RQR и очистка ICR](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=2099).

На H743VI и H723ZG в Debug и Release прошли по 21 операции MMIO.
Пробы подтверждают адреса граничных потоков DMA, последовательность
чтения ISR, маски ICR/RQR, запись PAR и настройку канала DMAMUX.
Передача по UART и DMA на физических H7 ещё не проверена.

Все 663 регрессионных теста прошли. Aero15t Release занимает
70 081 байт. SHA-256 совпадает с предыдущим образом
`f0fde622cadaa20efaedd30e7033a6f74555837b85087f212981af2675f337c4`.

## Нулевой указатель

В распознанном контексте типизированных DMA-представлений H743
константа 0 преобразуется в `nil`. Остальные числовые адреса
по-прежнему проверяются по размеру объекта и границам D2 SRAM.
ARM-проба сначала присваивает действительные адреса, читает четыре
байта, затем обнуляет `^Byte` и `^array[...] of Byte`. Проверены
два профиля H743 и две контрольные сборки H723 с явным `nil`.

## Полные проекты

- RFGrountH743 проходит привязку UART4, DMA2 и PAR. Следующая
  остановка в `uUART4DMA:255–256` на `NVIC_IntEnable` и именах
  `IVT_INT_DMA2_STR4`, `IVT_INT_UART4`.
- RoketPas проходит `I2C1AsyncRxBuf := 0`. Следующая остановка
  в `uI2C1DMA:66` на объявлении `sbit at I2C1_CR1.B0`.

~~~powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/run_h7_uart_dma_registers.py
python tests/run_h7_dma_array_pointers.py
python -m unittest discover -s tests -q
~~~

Машинные журналы `build/h7-uart-dma-registers/machine.json`
и `build/h7-dma-array-pointers/results.json`.
