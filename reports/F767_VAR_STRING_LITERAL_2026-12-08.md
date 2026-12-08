# Литерал в параметре VAR string на F767ZI

ARM Pascal переводит `TestFirstStr(5,'EHLO!',arh)` и `SendBufHeadCRC32('VER=',@cVER,Length(cVER))` в GOZ-Window. Для двух проверенных сигнатур он создаёт обёртку с изменяемым буфером из `N+1` байта. При каждом вызове буфер получает исходные `N` байтов и конечный ноль. Одинаковая длина для одного получателя использует одну обёртку.

В штатном `Trans485` оба литерала копируются по `SP+612` инструкциями `STRB`, включая нулевой байт. `TestFirstStr` получает указатель на временный буфер во втором аргументе, `SendBufHeadCRC32` — в первом. В отдельной mPARM-пробе получатели изменили первый байт каждого литерала и конечный ноль пятибайтового литерала. Повторный вызов получил исходные данные. Обход `VER=` до терминатора дал сумму 298. Сборки ARM Pascal Debug и Release воспроизвели все 11 значений при исполнении ARM-кода. [Вызов TestFirstStr](../legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst#L15473) · [Вызов SendBufHeadCRC32](../legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst#L15893) · [Значения и SHA-256](var-string-literal-tests.json)

В отдельной пробе mPARM сохраняет `@Header[0]` в переменной, и главная программа читает изменённый байт после возврата. Листинг размещает эти два литерала в разных статических слотах RAM, по четыре байта каждый. Длительность жизни адреса отличается от временного буфера обёртки. Адаптер отклоняет сохранение и передачу адреса с `MP016`.

Постоянные индексы проверяются по размеру буфера. В `TestFirstStr` значение `b` ограничено диапазоном `1..N` в точке вызова. Проверенная форма цикла инициализирует `i` нулём и читает `st1[i]` до `b-1` включительно. Если получатель использует сам `b` как индекс, все прочие обращения к нему должны оставлять его неизменным. В `SendBufHeadCRC32` локальный `Word` обнуляется перед `while head[i]`. Тело читает заголовок и выполняет один `Inc(i)`. Поскольку в `head[N]` записан нулевой терминатор, цикл завершается при `i=N`. Произвольный индекс, изменение проверенного счётчика, условное обнуление, двойной инкремент и перезапись терминатора перед обходом отклоняются с `MP016`. [Цикл сравнения](../legacy-snapshots/autonomy-20261206/GOZ-Window/Libs/uLibProc.mpas#L347) · [Обход заголовка](../legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet/uEtherFun.mpas#L28)

287 общих тестов прошли. Полный импорт GOZ-Window с новым понижением проходит `uTranslate` и `uMessage`. Без `systick-f767` он останавливается в `Timer/uTiming.mpas:58` на `STK_CTRL.B0 := 0`. С `systick-f767` следующая диагностика указывает на `DMA1_S5M0AR := @UART2ResiveBuf[0]` в `UART/uUSART2DMA.mpas:195`. Плата не использовалась.

```powershell
$env:PYTHONPATH='.'
python -m unittest discover -s tests -p 'test_*.py'
python tests/run_var_string_literal.py
python apc.py build legacy-snapshots/autonomy-20261206/GOZ-Window/GOZWindow.mppar --include-dir legacy-snapshots/include-dependencies/2a0aa9370b00a96b --profile release --output build/var-string-literal/goz-window --fix goz-window-ether-addresses
python apc.py build legacy-snapshots/autonomy-20261206/GOZ-Window/GOZWindow.mppar --include-dir legacy-snapshots/include-dependencies/2a0aa9370b00a96b --profile release --output build/var-string-literal/goz-window-systick --fix goz-window-ether-addresses --library systick-f767
```
