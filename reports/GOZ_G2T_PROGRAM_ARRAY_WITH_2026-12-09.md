# GOZ-G2T · индексный WITH в AddCodeLine

Опция `goz-g2t-compile-with` использует общую проверку для двух точных исходников GOZ-G2T. Проверяются SHA-256 `Compile/uCompile.mpas` и `VarConst/uMainVar.mpas`, импорты, поле индекса, границы блока и пять обращений к полям выбранной записи.

Архив `G2T.lst` вычисляет адрес записи один раз через `ProgCount × 68`. Затем записывает `CommandDW` по смещению 0, элементы `ArLongInt` начиная с +4 и `ArReal` начиная с +36. Хранилище `MainVar.CompileState.ProgCount` остаётся по адресу `0x2000F0FC`. Обычный массив `arPrograms` занимает 69 632 байта по адресу, выбранному компоновщиком.

В эмуляторе прошли по 72 сценария архивной процедуры, Debug и Release. Использованы три исходных парсера `mHexToWORDHL`, `mHexToDWORDHL` и `mHexToRealHL`. Совпали порядок и ширина 32-битных записей, значения, результат при несовпадении номера записи и частичные записи при неверной шестнадцатеричной цифре. Проверены записи 0, 1, 511 и 1 023 и штатные размеры параметров от 0 до 8. Соседние слова сохранились. Размеры тестовых BIN составили 2 057 Б в Debug и 1 477 Б в Release. [Машинная проба](../tests/run_goz_g2t_compile_with.py)

Сухой импорт точного снимка проходит `Compile/uCompile.mpas`. Следующая диагностика возникает в `Libs/uLibProc.mpas:289` при добавлении `.0` к `string[500]`.

```powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/run_goz_g2t_compile_with.py
python -m unittest test_f767_goz_window_compile_with
```
