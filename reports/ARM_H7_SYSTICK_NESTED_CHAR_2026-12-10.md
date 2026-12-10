# STM32H7. SysTick и запись Char во вложенные поля

Опция `--library systick-h7` включает имена `STK_CSR`, `STK_RVR`
и `STK_CVR` на H743VI и H723ZG. Адреса 0xE000E010, 0xE000E014
и 0xE000E018 подтверждены в руководстве Cortex-M7. Прямые обращения
выполняются одной 32-битной загрузкой или записью. После изменения
CSR сохраняется порядок DSB, затем ISB.
[ST PM0253, System timer](https://www.st.com/resource/en/programming_manual/pm0253-stm32f7-series-and-stm32h7-series-cortexm7-processor-programming-manual-stmicroelectronics.pdf#page=213).

Машинная модель проверила по 92 сценария SysTick в Debug и Release
на обеих целях. Проверены чтение и сброс COUNTFLAG, очистка текущего
счётчика, адреса и ширина операций, маски и барьеры. Самостоятельная
сборка исходного `uTicks` из рабочей копии RFGrountH743 проверена
по девяти обращениям SysTick и DWT. Подтверждена входная обёртка
вектора 15. Частота таймера и доставка прерываний на физической
плате не измерялись.

Присваивание ASCII или #0..#255 полю Char допускается, когда цепочка
доступа разрешается в запись и защищён тип конечного поля. В нейтральной
пробе проверены записи в локальную копию и переменную из интерфейса
другого модуля. В соседних полях остались исходные байты. В архивном
листинге RoketPas `MV.GPS.Status := 'V'` использует код 86 и STRB.

- RFGrountH743 проходит прямые имена SysTick и останавливается
  в `uCLI6:685` на чтении CVR внутри XOR. Архивный ARM-код вычисляет
  правый операнд перед чтением CVR. При дальнейшей поддержке нужно
  проверить порядок и число чтений.
- RoketPas проходит присваивание `MV.GPS.Status`. Следующая ошибка
  MP016 в `uControlRC:2109` на сравнении элемента Char-буфера с #0.

Все 650 регрессионных тестов прошли. Aero15t Release занимает
70 081 байт. SHA-256 контрольной сборки прежний
`f0fde622cadaa20efaedd30e7033a6f74555837b85087f212981af2675f337c4`.
Полных образов H743 для приложений пока нет.

~~~powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/run_h7_systick_record_char.py
python -m unittest discover -s tests -q
~~~

Машинные журналы `build/h7-systick-record-char/machine.json`
и `build/h7-systick-record-char/rfg-ticks/release/uticks-mmio.json`.
