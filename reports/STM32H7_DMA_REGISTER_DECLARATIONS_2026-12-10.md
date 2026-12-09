# STM32H743VI и STM32H723ZG · декларации регистров DMA

ARM Pascal принимает глобальные объявления DWord и
непрерывных массивов DWord с `absolute`, `volatile` и `sfr`
для конфигурационных и адресных регистров DMA1, DMA2, BDMA
и мультиплексоров DMAMUX1/2. Декларация остаётся привязана
к указанному адресу. Имена переменных можно выбирать по
назначению. Ширина доступа проверяется до передачи кода
генератору.

~~~pascal
var
  DMA1_S0M0AR: dword; absolute $4002001C; volatile; sfr;
  BDMA_C0M0AR: dword; absolute $58025414; volatile; sfr;
  RequestMux: array [0..7] of dword; absolute $58025800; volatile; sfr;
~~~

Карта рассчитана по границам банков каналов и генераторов
запросов в заголовках ST. Неверное выравнивание, подстановка
адреса SRAM, массив за границей одной группы и попытка
включить регистры состояния или очистки в эту декларацию
дают MP005. [STM32H743 CMSIS](https://raw.githubusercontent.com/STMicroelectronics/cmsis-device-h7/master/Include/stm32h743xx.h) ·
[STM32H723 CMSIS](https://raw.githubusercontent.com/STMicroelectronics/cmsis-device-h7/master/Include/stm32h723xx.h).

В Debug и Release на обеих целях машинная проба подтвердила
восемь отдельных 32-битных обращений в заданном порядке.
Два чтения одного счётчика получили разные значения и
попали в разные банки DMAMUX. Также прошли нейтральные
проверки D2/D3 SRAM, GPIO и IRQ H743 и Real/Extended H723.
Передача по DMA и физический стенд H7 остаются отдельными
проверками.

## Полные проекты

Побайтовые копии обоих проектов находятся под
`build/h743-full-checkpoint/`. После обеих сборок набор
SHA-256 совпал с исходными снимками. Первый блокер в
RoketPas — присваивание `Char` из индексированного
буфера через типизированный указатель, строка 304.
У RFGrountH743 первый блокер — привязка
`_System_CLOCK_IN_KHZ` на внутренний адрес старого
runtime 0x20000158, строка 14 модуля `uSystemInit`.
Переход к штатному хранилищу частоты ARM Pascal и обработка
индексированного Char остаются отдельными этапами.

~~~powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/run_h7_dma_sfr.py
~~~
