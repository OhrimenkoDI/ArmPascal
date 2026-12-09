# GOZ-Shuttle · Преобразования Mitsubishi Word и Hex

В архивном `SendDistSetColor` вызов `WordToStrWithZeros` передаёт `Word` в R0 и адрес `stw` в R1. Процедура по `0x08003C08` сначала пишет пять байтов `0x30` и ноль на позиции 5, затем заменяет значащие цифры справа налево. `array[5] of Char` в этом месте даёт шесть байтов. В кадр вызывающий код переносит только позиции 0–4. [Место вызова](../legacy-snapshots/listings-20261207/GOZ-Shuttle/G3D.lst#L42150) · [Машинная процедура](../legacy-snapshots/listings-20261207/GOZ-Shuttle/G3D.lst#L42236)

В `TransMitData` процедура `HexToByte` по `0x08003B10` получает в R0 адрес `strcrc` и возвращает в R0 байт. Она читает позиции 0 и 1 даже при недопустимом первом байте. Допустимы ASCII `0`–`9`, `A`–`F` и `a`–`f`. При другом байте результат равен нулю, в том числе для входного NUL. Третий байт не читается. Символьная таблица подтверждает три байта для `strcrc` в исходной прошивке. [Вызов](../legacy-snapshots/listings-20261207/GOZ-Shuttle/G3D.lst#L42599) · [Машинная процедура](../legacy-snapshots/listings-20261207/GOZ-Shuttle/G3D.lst#L43589) · [Карта RAM](../legacy-snapshots/listings-20261207/GOZ-Shuttle/G3D.lst#L57650)

Транслятор принимает доказуемые строковые и Char-буферы с подходящей ёмкостью. Имена процедур проекта сохраняют приоритет. Помощники ARM Pascal используют ограниченные открытые массивы. Короткий массив, дошедший до runtime, даёт Halt(201) до чтения или записи. Для десятичного преобразования использовано точное целочисленное деление Word на 10 через произведение и сдвиг.

## Проверка

В архиве, Debug и Release проверены все 65 536 десятичных Word и все 65 536 пар входных байтов. Результаты совпали с независимым эталоном. Шесть выборочных десятичных трасс совпали по порядку, ширине и данным всех записей. Шесть выборочных шестнадцатеричных трасс показали два чтения по одному байту. Для полного перебора Hex пара лежала в двух последних доступных байтах модели SRAM. Проверены три короткие передачи в runtime, в том числе пустой источник. Снимок, архивный BIN и листинг повторно сверены по SHA-256. Проверка проведена в Unicorn на синтетических буферах.

| Проба ARM | BIN | SHA-256 |
| --- | ---: | --- |
| Debug | 1 557 Б | d49c7b2ec87ce86575ae768b6afd812360f291c5fbf0b4e1d1200b6733ee5bb9 |
| Release | 1 293 Б | 02686b386e0b507eccebad3ea1f1c9ce2f99a25b30943e362fce2b85f2e49d0c |

~~~powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/audit_f767_legacy_bench_archive.py
python -m unittest tests.test_mitsubishi_conversions tests.test_hextolong
python tests/run_f767_shuttle_mitsubishi_conversions.py
python tests/run_f767_shuttle_mitsubishi_conversions.py --reuse
~~~

Результаты записаны в `build/f767-shuttle-mitsubishi-conversions/results.json`.
