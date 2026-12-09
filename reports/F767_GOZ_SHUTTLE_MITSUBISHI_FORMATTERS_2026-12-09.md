# GOZ-Shuttle · Форматы LongWordToStr и WordToHex

`LongWordToStr` в Mitsubishi получает беззнаковый 32-битный аргумент в R0 и адрес назначения в R1. Архив по `0x08004FCC` пишет десять ASCII-символов и ноль по смещению 10. Число выровнено вправо пробелами. Для нуля десятый символ равен `0`. `tempstr` объявлен как `string[25]`. [Вызов](../legacy-snapshots/listings-20261207/GOZ-Shuttle/G3D.lst#L41604) · [Машинная процедура](../legacy-snapshots/listings-20261207/GOZ-Shuttle/G3D.lst#L44660)

`WordToHex` получает 16-битный аргумент в R0 и адрес назначения в R1. Архив по `0x08003E18` пишет четыре ASCII-символа `0`–`9`, `A`–`F` старшей цифрой вперёд и ноль по смещению 4. В `SetMotSpeed` первые четыре байта последовательно переходят в позиции 7–10 до расчёта CRC. [Вызов и перенос полей](../legacy-snapshots/listings-20261207/GOZ-Shuttle/G3D.lst#L44432) · [Машинная процедура](../legacy-snapshots/listings-20261207/GOZ-Shuttle/G3D.lst#L44467)

Транслятор принимает именованные буферы String и Char достаточной ёмкости. Помощник проверяет размер открытого массива перед первой записью. Реализация сохраняет порядок однобайтовых записей архива. В десятичном цикле остаток строится из одного частного на цифру. Шестнадцатеричный формат использует имеющуюся таблицу `HexDigits`.

## Проверка

В Debug и Release все 65 536 входов WordToHex и 10 411 чисел LongWordToStr совпали с архивом и независимым эталоном. Десятичная выборка включает ноль, степени 2 и 10 с соседними значениями, границу знакового 32-битного диапазона, 4 294 967 295 и 10 000 псевдослучайных входов с фиксированным seed. На каждом профиле совпали полные байтовые трассы семи контрольных входов на функцию. Соседние байты сохранились. Два коротких буфера отклонены с Halt(201) до записи. Снимок, архивный BIN и листинг повторно сверены по SHA-256. Проверка проведена в Unicorn.

| Проба ARM | BIN | SHA-256 |
| --- | ---: | --- |
| Debug | 1 489 Б | 99946a98572fae6f428270d8d08cf31973ec49ab9bf4fbc4e199af089637eb39 |
| Release | 1 277 Б | b2eb80f0eda19f21cf27a686986c009c093d85f813e4c1febb3d2279d8e6530e |

~~~powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/audit_f767_legacy_bench_archive.py
python -m unittest tests.test_mitsubishi_conversions tests.test_hextolong
python tests/run_f767_shuttle_mitsubishi_formatters.py
python tests/run_f767_shuttle_mitsubishi_formatters.py --reuse
~~~

Результаты записаны в `build/f767-shuttle-mitsubishi-formatters/results.json`.
