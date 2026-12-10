# ARM Pascal · volatile RAM, USB FIFO и IntToStr

## Volatile и USB FIFO

Поддержано обычное приватное DWord с `volatile`. Чтение
и запись выполняются отдельными 32-битными LDR и STR
через runtime. При присваивании выражение вычисляется один раз.
Преобразование `^DWord(адрес)` сохраняет тип локального
указателя и вычисляет адрес исходным выражением.

В девяти сценариях из архива RFGrountH743 проверено чтение
FIFO и запись в volatile-приёмник. На каждый вариант H7
совпали 1 086 событий в порядке «чтение FIFO, запись в RAM»,
включая случай нулевой длины и значение счётчика 2 047.
Два последовательных чтения volatile RAM получили разные
значения, поданные моделью памяти.

Для H743VI/H723ZG проверены DWord-объявления DEMCR, DWT_CTRL,
DWT_CYCCNT и DWT_LAR. Шесть событий чтения и записи совпали
с последовательностью из листинга RFGrountH743. Эмулятор
проверяет обращения ARM к адресам и ширину доступа.
[Руководство ARMv7-M по DWT](https://support.arm.com/documentation/ddi0403/d/Debug-Architecture/ARMv7-M-Debug/The-Data-Watchpoint-and-Trace-unit/DWT-register-summary?lang=en).
[Карта отладочных регистров STM32H743](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=3238).

## IntToStr

С архивной реализацией RoketPas в `0x080092EC–0x08009376`
совпали все 65 536 значений Integer. Проба проверила шесть
позиций с пробелами слева, нулевой терминатор и сохранение
соседних байтов. В новой реализации модуль берётся после
расширения до LongInt, поэтому `−32768` проходит общий путь.
Машинные пробы выполнены на H743VI и H723ZG в Debug и Release.

## Контрольные проекты

RoketPas проходит IntToStr и останавливается в `uCLI6:992`
на добавлении элемента строки к самой строке в выражении
`Cmd := Cmd + cli6Buf[Pos]`.

RFGrountH743 проходит проверку модуля USB и объявлений
DWT в uTicks. Следующая остановка в `USART/uELRSTBS:544` на
Char-преобразовании индексированного поля массива записей.
Полных BIN H743 пока нет. Стендовые проверки H7 ещё нужны.

Все 645 регрессионных тестов прошли. Aero15t Release
из 34 исходников побайтно совпал с предыдущей полной
сборкой. Flash 70 081 байт, RAM 50 112 байт, SHA-256
`f0fde622cadaa20efaedd30e7033a6f74555837b85087f212981af2675f337c4`.

~~~powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/run_h7_volatile_fifo.py
python tests/run_h7_var_string_expressions.py
~~~
